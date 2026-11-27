"""
Transporte K-line (ISO 9141-2) a través del puente Arduino.

El Arduino corre el sketch puente:

    Serial  (USB, 115200)  <->  kline (SoftwareSerial pines 10/11, 10400)

y entiende el comando 'I': ejecuta el init de 5 baudios sobre la K-line
y reporta "KINIT <K1> <K2> <ack>" por USB. Todo lo demás que llegue por
USB lo reenvía byte a byte a la línea y devuelve un ACK por USB.

Secuencia de una consulta modo-01:

    Python  -> 68 6A F1 01 <pid> <cksum>   (byte a byte por USB)
    Arduino -> kline pin 11 (cada byte a 10400 baud)
    Bus     -> eco de cada byte + trama de respuesta
    Arduino -> Serial: eco USB + eco de bus + respuesta ECU
    Python  -> ignora ecos, ancla en 48 6B 28 y valida checksum

La línea K es half-duplex: cada byte transmitido vuelve por RX. Por eso
el receptor descarta todo hasta el encabezado de respuesta 48 6B 28.

La sesión K-line se reinicia cerrando y reabriendo el puerto serie:
abrir el COM resetea el Arduino (DTR) y el flag de init queda limpio.
"""

import logging
import time
from dataclasses import dataclass

import serial
from obd import OBDStatus

logger = logging.getLogger(__name__)

# Encabezado de las respuestas ISO 9141-2 de la ECU:
# formato físico 0x48, destino tester 0x6B, origen ECU 0x28.
_RSP_HDR = (0x48, 0x6B, 0x28)
_REQ_HDR = (0x68, 0x6A, 0xF1)   # fmt, tgt=ECU, src=tester

_BYTE_GAP = 0.004               # pausa entre bytes al transmitir
_INTER_BYTE = 0.15              # silencio que cierra una respuesta
_RSP_TIMEOUT = 1.5              # tope total de espera por respuesta
_INIT_TIMEOUT = 8.0             # el 5-baud init dura ~2.2 s + márgenes

# Decodificadores modo-01: pid -> (unidad, función de bytes de datos).
# Solo se reportan PIDs aquí listados; el resto llega como nulo.
def _pct(d):      return d[0] * 100.0 / 255.0
def _temp(d):     return d[0] - 40.0
def _trim(d):     return (d[0] - 128.0) * 100.0 / 128.0
def _u16(d):      return d[0] * 256.0 + d[1]

_DECODERS = {
    0x04: ("percent", _pct),                          # engine_load
    0x05: ("celsius", _temp),                         # coolant_temp
    0x06: ("percent", _trim),                         # stft banco 1
    0x07: ("percent", _trim),                         # ltft banco 1
    0x08: ("percent", _trim),                         # stft banco 2
    0x09: ("percent", _trim),                         # ltft banco 2
    0x0A: ("kilopascal", lambda d: d[0] * 3.0),       # fuel_pressure
    0x0B: ("kilopascal", lambda d: float(d[0])),      # intake_pressure
    0x0C: ("revolutions_per_minute", lambda d: _u16(d) / 4.0),  # rpm
    0x0D: ("kilometer_per_hour", lambda d: float(d[0])),        # speed
    0x0E: ("degree", lambda d: d[0] / 2.0 - 64.0),    # timing_advance
    0x0F: ("celsius", _temp),                         # intake_temp
    0x10: ("grams_per_second", lambda d: _u16(d) / 100.0),      # maf
    0x11: ("percent", _pct),                          # throttle_pos
    0x14: ("volt", lambda d: d[0] * 0.005),           # o2_b1s1
    0x15: ("volt", lambda d: d[0] * 0.005),           # o2_b1s2
    0x1F: ("second", _u16),                           # run_time
    0x2F: ("percent", _pct),                          # fuel_level
    0x33: ("kilopascal", lambda d: float(d[0])),      # barometric
    0x42: ("volt", lambda d: _u16(d) / 1000.0),       # control_mod_voltage
    0x43: ("percent", lambda d: _u16(d) * 100.0 / 255.0),       # abs_load
    0x44: ("ratio", lambda d: _u16(d) / 32768.0),     # equiv_ratio
    0x45: ("percent", _pct),                          # relative_throttle
    0x46: ("celsius", _temp),                         # ambient_air_temp
    0x5C: ("celsius", _temp),                         # engine_oil_temp
    0x5E: ("liters_per_hour", lambda d: _u16(d) * 0.05),        # fuel_rate
}


@dataclass
class _KValue:
    """Valor con unidad, compatible con pint.Quantity (magnitude/units)."""
    magnitude: float
    units: str


class _KResponse:
    """Respuesta compatible con obd.OBDResponse (is_null/value)."""

    def __init__(self, value: _KValue | None):
        self.value = value

    def is_null(self) -> bool:
        return self.value is None


class KLineSession:
    """
    Sesión ISO 9141-2 sobre el puente Arduino.

    Expone el subconjunto del API de ``obd.OBD`` que usa OBDScanner:
    ``query()``, ``status()``, ``close()`` y el flag ``key_bytes``.
    """

    def __init__(self, port: str, baudrate: int = 115200):
        self._port = port
        self._ser = serial.Serial(port=port, baudrate=baudrate,
                                  timeout=0.05)
        self._ready = False
        self.key_bytes: tuple[int, int] | None = None

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------
    def init(self) -> bool:
        """
        Dispara el init de 5 baudios en el Arduino y valida el handshake.

        Returns:
            True si la ECU respondió 55 + K1 + K2 y el ACK final.
        """
        self._ser.reset_input_buffer()
        self._ser.write(b'I')
        deadline = time.monotonic() + _INIT_TIMEOUT
        buf = bytearray()
        while time.monotonic() < deadline:
            buf += self._ser.read(64)
            nl = buf.find(b'\n')
            if nl < 0:
                continue
            line = bytes(buf[:nl]).decode(errors="replace").strip()
            if not line.startswith("KINIT"):
                continue
            if "FAIL" in line:
                logger.warning("KINIT FAIL: la ECU no respondió al "
                               "init de 5 baudios.")
                return False
            try:
                k1, k2, ack = (int(h, 16) for h in line.split()[1:4])
            except (ValueError, IndexError):
                logger.warning("Línea KINIT irreconocible: %r", line)
                return False
            self.key_bytes = (k1, k2)
            self._ready = True
            logger.info("K-line init OK: K1=%02X K2=%02X ack=%02X",
                        k1, k2, ack)
            return True
        logger.warning("Timeout esperando KINIT del Arduino.")
        return False

    def status(self) -> OBDStatus:
        return (OBDStatus.CAR_CONNECTED if self._ready
                else OBDStatus.NOT_CONNECTED)

    def is_connected(self) -> bool:
        return self._ready

    def close(self) -> None:
        self._ready = False
        if self._ser.is_open:
            self._ser.close()

    # ------------------------------------------------------------------
    # Protocolo
    # ------------------------------------------------------------------
    def request(self, mode: int, pid: int) -> bytes | None:
        """
        Envía una trama ISO 9141-2 (68 6A F1 <modo> <pid> <cksum>) y
        devuelve los bytes de datos de la respuesta, o None si no hubo
        trama válida (timeout, checksum malo, modo/pid distinto).
        """
        if not self._ready:
            return None
        frame = bytes((*_REQ_HDR, mode, pid))
        frame += bytes([sum(frame) & 0xFF])

        self._ser.reset_input_buffer()
        for b in frame:
            self._ser.write(bytes([b]))
            time.sleep(_BYTE_GAP)

        buf = bytearray()
        deadline = time.monotonic() + _RSP_TIMEOUT
        last_rx = 0.0
        while time.monotonic() < deadline:
            chunk = self._ser.read(32)
            if chunk:
                buf += chunk
                last_rx = time.monotonic()
            elif last_rx and time.monotonic() - last_rx > _INTER_BYTE:
                break
        return self._parse(mode, pid, bytes(buf))

    @staticmethod
    def _parse(mode: int, pid: int, rx: bytes) -> bytes | None:
        """Ancla en 48 6B 28 y busca la primera trama con checksum válido."""
        want_mode = mode + 0x40
        for i in range(len(rx) - 5):
            if rx[i:i + 3] != bytes(_RSP_HDR):
                continue
            if rx[i + 3] != want_mode or rx[i + 4] != pid:
                continue
            for end in range(i + 6, len(rx) + 1):
                frame = rx[i:end]
                if sum(frame[:-1]) & 0xFF == frame[-1]:
                    return frame[5:-1]
            return None            # encabezado visto pero sin cierre válido
        return None

    # ------------------------------------------------------------------
    # Fachada tipo python-OBD
    # ------------------------------------------------------------------
    def query(self, command, force: bool = False) -> _KResponse:
        """
        Equivalente a ``obd.OBD.query`` para comandos modo-01.

        Los comandos AT (ELM_VOLTAGE y afines) y los PIDs sin
        decodificador devuelven respuesta nula — el scanner los omite.
        """
        raw = getattr(command, "command", b"") or b""
        if raw.startswith(b"AT") or len(raw) < 4:
            return _KResponse(None)
        try:
            mode = int(raw[:2], 16)
            pid = int(raw[2:4], 16)
        except ValueError:
            return _KResponse(None)
        if mode != 0x01 or pid not in _DECODERS:
            return _KResponse(None)

        data = self.request(mode, pid)
        if data is None:
            return _KResponse(None)
        unit, decode = _DECODERS[pid]
        try:
            return _KResponse(_KValue(decode(data), unit))
        except (IndexError, TypeError):
            return _KResponse(None)
