"""
Handler de pyserial para adaptadores ELM327 Bluetooth Low Energy (BLE).

Permite usar una URL del estilo:

    ble://AA:BB:CC:DD:EE:FF
    ble://AA:BB:CC:DD:EE:FF?w=<write_uuid>&n=<notify_uuid>

Registrando ``src.obd.serial_handlers`` en
``serial.protocol_handler_packages``, ``serial.serial_for_url("ble://...")``
instancia esta clase. Como python-OBD llama internamente a
``serial_for_url``, el ELM327 BLE queda 100% compatible con la librería:
los comandos AT se envían por la característica *write* y las respuestas
llegan por *notify* como si fueran bytes de un puerto COM.

Patrón de los clones ELM327 BLE típicos (servicio 0000fff0):
    - fff1 [write, write-without-response, notify]  <- canal bidireccional
    - fff2 [write, write-without-response]

Internamente: bleak es async y pyserial es sync/bloqueante, así que se
corre un event loop asyncio en un hilo dedicado y las notificaciones se
encolan en un ``queue.Queue`` que ``read()`` consume respetando
``self.timeout`` (contrato pyserial).
"""

import asyncio
import logging
import queue
import threading
import time
from concurrent.futures import TimeoutError as FuturesTimeoutError
from urllib.parse import parse_qs, urlparse

import serial
from serial.serialutil import SerialBase, SerialException

logger = logging.getLogger(__name__)

# UUIDs por defecto (servicio fff0 de los clones ELM327 BLE)
DEFAULT_WRITE_UUID = "0000fff1-0000-1000-8000-00805f9b34fb"
DEFAULT_NOTIFY_UUID = "0000fff1-0000-1000-8000-00805f9b34fb"

_CONNECT_TIMEOUT = 40      # segundos para conectar BLE (en Windows bleak
                           # escanea + conecta + enumera servicios)
_WRITE_TIMEOUT = 5         # segundos para confirmar una escritura GATT


class Serial(SerialBase):
    """
    Emula un puerto serie sobre BLE (serial-over-GATT).

    ``self.port`` contiene la URL ``ble://...`` que serial_for_url asigna
    antes de llamar a ``open()``.
    """

    def __init__(self, *args, **kwargs):
        # Estado BLE: se inicializa vacío y se llena en open()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: threading.Thread | None = None
        self._client = None                      # BleakClient
        self._write_uuid: str | None = None
        self._notify_uuid: str | None = None
        self._rx_queue: queue.Queue[bytes] = queue.Queue()
        # Header OBD a inyectar con ATSH antes de la primera consulta
        # (algunos vehículos no responden el broadcast 7DF, solo físicos)
        self._header: str | None = None
        self._header_sent = False
        super().__init__(*args, **kwargs)

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------
    def open(self) -> None:
        """Conecta al adaptador BLE y activa las notificaciones GATT."""
        if self.is_open:
            raise SerialException("El puerto BLE ya está abierto.")

        address, write_uuid, notify_uuid, header = \
            self._parse_url(self.port)
        self._write_uuid = write_uuid
        self._notify_uuid = notify_uuid
        self._header = header
        self._header_sent = False

        # bleak es async: corremos su event loop en un hilo dedicado
        self._loop = asyncio.new_event_loop()
        self._loop_thread = threading.Thread(
            target=self._loop.run_forever, daemon=True, name="ble-loop")
        self._loop_thread.start()

        fut = asyncio.run_coroutine_threadsafe(
            self._connect_and_listen(address, notify_uuid), self._loop)
        try:
            fut.result(timeout=_CONNECT_TIMEOUT)
        except FuturesTimeoutError as exc:
            # Cancela el connect en vuelo y cierra la sesión medio-abierta:
            # si queda colgada en Windows puede envenenar el próximo intento.
            fut.cancel()
            self._cleanup_failed_open()
            raise SerialException(
                f"Timeout ({_CONNECT_TIMEOUT} s) esperando al adaptador "
                f"BLE {address}: no responde. Verifica la MAC con "
                f"'python -m src.check_setup --scan-ble' y que el "
                f"adaptador esté energizado (switch ON) y cerca del PC."
            ) from exc
        except Exception as exc:
            self._cleanup_failed_open()
            # Algunas excepciones (TimeoutError, errores WinRT) tienen
            # str() vacío; incluir el nombre del tipo para diagnóstico.
            detail = str(exc) or type(exc).__name__
            raise SerialException(
                f"No se pudo conectar al adaptador BLE {address}: {detail}"
            ) from exc

        self.is_open = True
        logger.info("Puerto BLE abierto: %s (write=%s, notify=%s)",
                    address, write_uuid, notify_uuid)

    def close(self) -> None:
        """Desconecta el cliente BLE y detiene el event loop."""
        if not self.is_open:
            return
        self.is_open = False
        try:
            self._run(self._disconnect())
        except Exception as exc:
            logger.warning("Error desconectando BLE: %s", exc)
        self._stop_loop()

    # ------------------------------------------------------------------
    # I/O (contrato pyserial)
    # ------------------------------------------------------------------
    @property
    def in_waiting(self) -> int:
        """Bytes disponibles en la cola de recepción."""
        return sum(len(chunk) for chunk in self._rx_queue.queue)

    def read(self, size: int = 1) -> bytes:
        """
        Lee hasta ``size`` bytes respetando ``self.timeout``.

        - timeout=None  -> bloquea hasta tener los size bytes.
        - timeout>0     -> espera como máximo ``timeout`` segundos en total.
        - timeout=0     -> no bloquea; devuelve lo que haya.
        """
        if not self.is_open:
            raise SerialException("Puerto BLE cerrado.")

        out = bytearray()
        deadline = None
        if self.timeout is not None and self.timeout > 0:
            deadline = time.monotonic() + self.timeout

        while len(out) < size:
            if self.timeout is None:
                wait = None                     # bloqueo indefinido
            elif self.timeout == 0:
                wait = 0                        # no bloqueante
            else:
                wait = deadline - time.monotonic()
                if wait <= 0:
                    break                       # timeout cumplido

            try:
                chunk = self._rx_queue.get(timeout=wait)
                out += chunk
            except queue.Empty:
                break
        logger.debug("BLE read(%d) -> %r", size, bytes(out))
        return bytes(out)

    def write(self, data) -> int:
        """Escribe bytes en la característica GATT (canal serie BLE)."""
        if not self.is_open or self._client is None:
            raise SerialException("Puerto BLE cerrado.")
        payload = bytes(data)
        cmd = payload.strip().upper()
        # ATZ/ATWS/ATD restauran el header de fábrica (7DF):
        # hay que volver a inyectar ATSH antes del próximo comando OBD.
        if cmd.startswith(b"ATZ") or cmd.startswith(b"ATWS") or cmd == b"ATD":
            self._header_sent = False
        if (self._header is not None and not self._header_sent
                and cmd and not cmd.startswith(b"AT")):
            self._send_at_header()
        logger.debug("BLE TX %d bytes: %r", len(payload), payload)
        self._gatt_write(payload)
        return len(payload)

    def _gatt_write(self, payload: bytes) -> None:
        """Escritura GATT bloqueante con timeout."""
        fut = asyncio.run_coroutine_threadsafe(
            self._client.write_gatt_char(
                self._write_uuid, payload, response=False),
            self._loop,
        )
        fut.result(timeout=_WRITE_TIMEOUT)

    def _send_at_header(self) -> None:
        """
        Envía ``ATSH<header>`` y descarta su respuesta hasta el prompt '>'.

        Se ejecuta transparente al host: la respuesta del ATSH se consume
        aquí para no contaminar la siguiente lectura del comando real.
        """
        cmd = f"ATSH{self._header}\r".encode()
        logger.debug("BLE TX header: %r", cmd)
        self._gatt_write(cmd)
        buf = bytearray()
        deadline = time.monotonic() + 3.0
        while b">" not in buf:
            wait = deadline - time.monotonic()
            if wait <= 0:
                break
            try:
                buf += self._rx_queue.get(timeout=wait)
            except queue.Empty:
                break
        logger.debug("ATSH resp: %r", bytes(buf))
        self._header_sent = True
        self.reset_input_buffer()

    def reset_input_buffer(self) -> None:
        """Vacía la cola de recepción (equivalente a flushInput)."""
        try:
            while True:
                self._rx_queue.get_nowait()
        except queue.Empty:
            pass

    def reset_output_buffer(self) -> None:
        """No hay buffer de salida en BLE: escritura es directa."""

    def flush(self) -> None:
        """Las escrituras BLE son inmediatas; nada que drenar."""

    def _reconfigure_port(self, *args, **kwargs) -> None:
        """BLE no tiene baudrate/parity/etc.: parámetros serie se ignoran."""

    # ------------------------------------------------------------------
    # Async internals
    # ------------------------------------------------------------------
    def _run(self, coro):
        """Ejecuta una corrutina en el loop BLE y espera su resultado."""
        return asyncio.run_coroutine_threadsafe(
            coro, self._loop).result(timeout=_CONNECT_TIMEOUT)

    async def _connect_and_listen(self, address: str, notify_uuid: str):
        """Conecta por BLE y suscribe las notificaciones del canal serie."""
        from bleak import BleakClient

        client = BleakClient(address, timeout=_CONNECT_TIMEOUT)
        # Guardar la referencia YA: si connect() queda a medias (timeout),
        # _cleanup_failed_open necesita el cliente para desconectarlo.
        self._client = client
        await client.connect()

        def _on_notify(_characteristic, data: bytearray):
            logger.debug("BLE RX: %r", bytes(data))
            self._rx_queue.put(bytes(data))

        await client.start_notify(notify_uuid, _on_notify)

    async def _disconnect(self):
        """Cierra la suscripción y la conexión GATT."""
        if self._client is not None:
            try:
                await self._client.stop_notify(self._notify_uuid)
            except Exception:
                pass
            try:
                await self._client.disconnect()
            except Exception as exc:
                logger.debug("Error en disconnect() BLE: %s", exc)
            self._client = None

    def _cleanup_failed_open(self) -> None:
        """
        Best-effort: desconecta el cliente medio-abierto antes de matar
        el event loop, para no dejar una sesión GATT zombi en Windows.
        """
        try:
            asyncio.run_coroutine_threadsafe(
                self._disconnect(), self._loop).result(timeout=5)
        except Exception:
            pass
        self._stop_loop()

    def _stop_loop(self) -> None:
        """Detiene el event loop y su hilo."""
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._loop_thread is not None:
            self._loop_thread.join(timeout=3)
        self._loop = None
        self._loop_thread = None

    # ------------------------------------------------------------------
    # URL parsing
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_url(url: str) -> tuple[str, str, str]:
        """
        Extrae MAC y UUIDs de una URL ble://.

        ``ble://MAC`` usa los UUIDs por defecto (fff1 write+notify).
        ``ble://MAC?w=uuid&n=uuid`` los sobreescribe.
        ``ble://MAC?sh=7E0`` inyecta ``ATSH 7E0`` antes de la primera
        consulta OBD (vehículos que no responden el broadcast 7DF).
        """
        parsed = urlparse(url)
        address = parsed.netloc or parsed.path.lstrip("/")
        if not address:
            raise SerialException("URL ble:// sin dirección MAC.")
        qs = parse_qs(parsed.query)
        write_uuid = qs.get("w", [DEFAULT_WRITE_UUID])[0]
        notify_uuid = qs.get("n", [DEFAULT_NOTIFY_UUID])[0]
        header = qs.get("sh", [None])[0]
        if header:
            header = header.upper()
        return address, write_uuid, notify_uuid, header
