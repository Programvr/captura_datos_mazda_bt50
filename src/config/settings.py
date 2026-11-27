"""
Configuración centralizada del proyecto.

Todas las variables se cargan desde el archivo .env en la raíz del proyecto.
Si una variable no existe, se usa el valor por defecto definido aquí.
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Carga el .env desde la raíz del proyecto (dos niveles arriba de este archivo)
ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(ENV_PATH)


@dataclass(frozen=True)
class Settings:
    """Objeto inmutable con toda la configuración del sistema."""

    # --- Conexión OBD (ELM327) ---
    obd_port: str | None          # Puerto COM. None = autodetección
    obd_baudrate: int             # Velocidad del puerto serie

    # --- Modo BLE (adaptadores ELM327 Bluetooth Low Energy) ---
    obd_ble_addr: str | None      # MAC del adaptador BLE. None = usar COM
    obd_ble_write_uuid: str       # Característica GATT de escritura
    obd_ble_notify_uuid: str      # Característica GATT de notificación

    # --- Protocolo OBD-II ---
    obd_protocol: str | None      # None = auto. '6' = CAN 11bit/500k (común)
    obd_header: str | None        # None = broadcast 7DF. '7E0' = ECU motor
    obd_pids: tuple[str, ...] | None  # PIDs consultados primero siempre
    # Si se define, el ciclo consulta SOLO estos PIDs (captura rápida
    # para validar cambios en tiempo real, p.ej. RPM vs acelerador).
    obd_only_pids: tuple[str, ...] | None
    # PIDs a NO consultar nunca (ahoran tiempo de ciclo cuando no
    # interesan, p.ej. SPEED o las lecturas de kilometraje).
    obd_exclude_pids: tuple[str, ...] | None

    # --- Transporte físico ---
    obd_transport: str            # 'obd' = ELM327 | 'kline' = puente Arduino

    # --- Almacenamiento local ---
    local_data_file: Path         # Archivo JSONL donde se guardan lecturas

    # --- Captura ---
    sample_interval: float        # Segundos entre ciclos de lectura
    vehicle_id: str               # Identificador del vehículo
    batch_size: int               # Lecturas por lote al escribir a disco


def load_settings() -> Settings:
    """
    Lee las variables de entorno y construye el objeto Settings.

    Returns:
        Settings: configuración lista para usar en toda la app.
    """
    obd_port = os.getenv("OBD_PORT", "").strip() or None

    local_data = os.getenv("LOCAL_DATA_FILE", "").strip()

    return Settings(
        obd_port=obd_port,
        obd_baudrate=int(os.getenv("OBD_BAUDRATE", "38400")),
        obd_ble_addr=os.getenv("OBD_BLE_ADDR", "").strip() or None,
        obd_ble_write_uuid=os.getenv(
            "OBD_BLE_WRITE_UUID",
            "0000fff1-0000-1000-8000-00805f9b34fb"),
        obd_ble_notify_uuid=os.getenv(
            "OBD_BLE_NOTIFY_UUID",
            "0000fff1-0000-1000-8000-00805f9b34fb"),
        obd_protocol=os.getenv("OBD_PROTOCOL", "").strip() or None,
        obd_header=os.getenv("OBD_HEADER", "").strip() or None,
        obd_pids=_parse_pid_list(os.getenv("OBD_PIDS", "")),
        obd_only_pids=_parse_pid_list(os.getenv("OBD_ONLY_PIDS", "")),
        obd_exclude_pids=_parse_pid_list(os.getenv("OBD_EXCLUDE_PIDS", "")),
        obd_transport=os.getenv("OBD_TRANSPORT", "obd").strip().lower(),
        local_data_file=(
            Path(local_data) if local_data
            else Path(__file__).resolve().parents[2]
            / "data" / "readings_local.jsonl"),
        sample_interval=float(os.getenv("SAMPLE_INTERVAL_SECONDS", "0.5")),
        vehicle_id=os.getenv("VEHICLE_ID", "vehiculo_desconocido"),
        batch_size=int(os.getenv("BATCH_SIZE", "10")),
    )


def _parse_pid_list(raw: str) -> tuple[str, ...] | None:
    """'RPM,SPEED' -> ('RPM','SPEED'). None si la variable está vacía."""
    names = tuple(n.strip().upper() for n in raw.split(",") if n.strip())
    return names or None
