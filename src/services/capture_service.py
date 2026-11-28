"""
Servicio de captura: orquesta el ciclo completo.

Responsabilidades:
    1. Abrir conexión con el ELM327.
    2. Verificar que el archivo de datos local es escribible.
    3. Loop infinito: leer PIDs -> construir OBDReading -> buffer -> flush.
    4. Manejar desconexiones del escáner reconectando automáticamente.
    5. Cierre limpio con Ctrl+C (KeyboardInterrupt).

Cada ejecución genera un `session_id` (UUID) que se graba en todos los
documentos: así el graficador puede dibujar "un viaje" filtrando por sesión.
"""

import json
import logging
import time
import uuid

from src.config.settings import Settings
from src.models.reading import OBDReading
from src.obd.scanner import OBDScanner
from src.repositories.local_repository import LocalReadingRepository

logger = logging.getLogger(__name__)

# Pausa antes de reintentar una conexión perdida (segundos)
RECONNECT_DELAY = 5

# Glitch típico del ELM327: un sensor reporta una caída de UN solo
# ciclo y vuelve (rpm 1331→0→1540). Una bajada mayor a _DIP_FRACTION
# del último valor no se escribe; solo pasa si el nivel bajo se
# confirma en el ciclo siguiente (un ciclo de retraso en caídas
# reales).
_DIP_FRACTION = 0.4


class CaptureService:
    """Coordina escáner + repositorio para capturar y guardar datos OBD-II."""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._scanner = OBDScanner(
            port=settings.obd_port,
            baudrate=settings.obd_baudrate,
            ble_addr=settings.obd_ble_addr,
            ble_write_uuid=settings.obd_ble_write_uuid,
            ble_notify_uuid=settings.obd_ble_notify_uuid,
            protocol=settings.obd_protocol,
            header=settings.obd_header,
            priority_pids=settings.obd_pids,
            only_pids=settings.obd_only_pids,
            exclude_pids=settings.obd_exclude_pids,
            transport=settings.obd_transport,
        )
        self._repository = LocalReadingRepository(
            path=settings.local_data_file)
        # Último valor escrito por PID + caída sospechosa pendiente de
        # confirmar: filtra los glitches de un ciclo antes de persistir.
        self._last_values: dict[str, float] = {}
        self._pending_dip: dict[str, float] = {}
        # Canal de control del dashboard: JSON con la lista de PIDs a
        # capturar; vive junto al archivo de datos y se relee en cada
        # ciclo (solo si cambió el mtime).
        self._control_file = (settings.local_data_file.parent
                              / "pids_select.json")
        self._control_mtime = -1.0

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Arranca la captura. Bloquea hasta que el usuario pulse Ctrl+C."""
        if not self._repository.ping():
            logger.warning(
                "No se puede escribir el archivo de datos local: "
                "las lecturas solo vivirán en el log. Revisa permisos "
                "de la carpeta data/ o ajusta LOCAL_DATA_FILE en .env.")
        session_id = uuid.uuid4().hex[:12]
        logger.info("Sesión de captura iniciada: %s", session_id)

        try:
            self._capture_loop(session_id)
        except KeyboardInterrupt:
            logger.info("Captura detenida por el usuario.")
        finally:
            self._shutdown()

    # ------------------------------------------------------------------
    # Loop principal
    # ------------------------------------------------------------------
    def _capture_loop(self, session_id: str) -> None:
        """Reconecta si es necesario y captura lecturas indefinidamente."""
        empty_streak = 0
        while True:
            if not self._scanner.is_connected():
                if not self._try_reconnect():
                    time.sleep(RECONNECT_DELAY)
                    continue

            self._sync_wanted_pids()
            reading = self._build_reading(session_id)

            if reading.is_empty():
                empty_streak += 1
                logger.warning("Ciclo sin datos: el vehículo no respondió.")
                if empty_streak >= 2:
                    # Silencio sostenido: la sesión murió aunque el estado
                    # diga CAR_CONNECTED. Una reconexión abre una ventana
                    # nueva donde el gateway vuelve a responder.
                    logger.warning(
                        "Reconectando tras %d ciclos vacíos.", empty_streak)
                    self._scanner.close()
                    empty_streak = 0
            else:
                empty_streak = 0
                self._repository.add_to_buffer(reading.to_document())
                logger.info(
                    "Lectura #%d | %d PIDs | %s",
                    self._repository.buffer_size(),
                    len(reading.readings),
                    reading.readings,
                )

            if self._repository.buffer_size() >= self._settings.batch_size:
                self._repository.flush()

            time.sleep(self._settings.sample_interval)

    def _try_reconnect(self) -> bool:
        """Intenta (re)conectar con el adaptador. True si lo logra."""
        self._scanner.close()
        return self._scanner.connect()

    def _sync_wanted_pids(self) -> None:
        """
        Relee data/pids_select.json: el dashboard lo escribe para
        cambiar los PIDs capturados sin reiniciar el proceso. Si el
        archivo desaparece se vuelve al ciclo normal.
        """
        try:
            mtime = self._control_file.stat().st_mtime
        except OSError:
            if self._control_mtime >= 0:
                self._control_mtime = -1.0
                self._scanner.set_wanted_pids(None)
            return
        if mtime == self._control_mtime:
            return
        self._control_mtime = mtime
        try:
            names = json.loads(self._control_file.read_text(
                encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(names, list):
            self._scanner.set_wanted_pids([str(n) for n in names])

    # ------------------------------------------------------------------
    # Construcción de una lectura
    # ------------------------------------------------------------------
    def _build_reading(self, session_id: str) -> OBDReading:
        """
        Ejecuta un ciclo completo de consulta de PIDs y empaqueta el
        resultado en un OBDReading listo para persistir.
        """
        reading = OBDReading(
            session_id=session_id,
            vehicle_id=self._settings.vehicle_id,
        )
        for name, value, unit in self._scanner.read_all_supported():
            key = name.lower()
            if isinstance(value, (int, float)) \
                    and not isinstance(value, bool):
                last = self._last_values.get(key)
                if last is not None and last > 0:
                    low_level = last * (1.0 - _DIP_FRACTION)
                    if key in self._pending_dip:
                        del self._pending_dip[key]
                        # El nivel bajo se confirmó: era una caída
                        # real — pasa con un ciclo de retraso. Si el
                        # valor rebota, el pendiente era glitch y ya
                        # se descartó sin escribirse.
                    elif value <= low_level:
                        # Bajada brusca de un solo ciclo: no se
                        # escribe; se decide con la próxima lectura.
                        self._pending_dip[key] = float(value)
                        continue
                self._last_values[key] = float(value)
            reading.add(pid_name=name, value=value, unit=unit)
        return reading

    # ------------------------------------------------------------------
    # Cierre limpio
    # ------------------------------------------------------------------
    def _shutdown(self) -> None:
        """Libera recursos: primero el escáner, luego el archivo de datos."""
        self._scanner.close()
        self._repository.close()
        logger.info("Servicio finalizado correctamente.")
