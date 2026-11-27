"""
Modelo de datos para una lectura OBD-II.

Cada instancia representa UN ciclo de captura: un documento que se
guarda como una línea JSON en `data/readings_local.jsonl`.
El formato está diseñado para que graficar sea trivial:

    - `timestamp`: eje X (fecha/hora real en UTC, ISO 8601)
    - cada PID se guarda como campo plano dentro de `readings`, p.ej:
        readings.rpm = 2500.0
        readings.speed = 80.0
    - `units` guarda la unidad de cada PID sin mezclarla con el valor numérico,
      así el programa graficador puede etiquetar ejes sin parsear strings.

Documento resultante (una línea del JSONL):

    {
        "session_id": "a1b2c3...",
        "vehicle_id": "mi_vehiculo",
        "timestamp": "2026-11-03T17:55:00+00:00",
        "readings": {
            "rpm": 2500.0,
            "speed": 80.0,
            "coolant_temp": 92,
            "throttle_pos": 25.5
        },
        "units": {
            "rpm": "rpm",
            "speed": "kph",
            "coolant_temp": "degC",
            "throttle_pos": "percent"
        }
    }
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class OBDReading:
    """Una muestra completa de todos los PIDs leídos en un instante."""

    session_id: str                        # Agrupa todas las lecturas de un viaje
    vehicle_id: str                        # Permite filtrar por vehículo
    timestamp: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    readings: dict[str, float] = field(default_factory=dict)
    units: dict[str, str] = field(default_factory=dict)

    def add(self, pid_name: str, value, unit: str = "") -> None:
        """
        Agrega el valor de un PID a la lectura.

        Args:
            pid_name: nombre corto del comando OBD (p.ej. "RPM", "SPEED").
            value: valor numérico. Si es None o no convertible, se ignora.
            unit: unidad de medida como texto (p.ej. "rpm", "kph").
        """
        if value is None:
            return
        try:
            self.readings[pid_name.lower()] = float(value)
        except (TypeError, ValueError):
            return  # Valor no numérico (p.ej. string de estado): se descarta
        self.units[pid_name.lower()] = unit

    def to_document(self) -> dict:
        """
        Convierte la lectura al diccionario que se guarda en el archivo.

        Returns:
            dict listo para serializar como una línea JSONL.
        """
        return {
            "session_id": self.session_id,
            "vehicle_id": self.vehicle_id,
            "timestamp": self.timestamp,
            "readings": self.readings,
            "units": self.units,
        }

    def is_empty(self) -> bool:
        """True si no se capturó ningún dato válido en este ciclo."""
        return len(self.readings) == 0
