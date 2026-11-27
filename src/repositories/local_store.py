"""Almacenamiento local de lecturas OBD-II.

Todas las lecturas capturadas se guardan aquí en formato JSON Lines
(una lectura por línea) en `data/readings_local.jsonl`.

¿Por qué JSONL y no SQLite/CSV?
    - Los documentos ya son dicts nativos-JSON: cero transformación.
    - Append por línea: un cierre abrupto solo puede corromper la última
      línea, nunca el archivo entero.
    - Sin dependencias ni esquema fijo: los PIDs varían entre sesiones.
    - El CSV queda para el usuario final (dashboard/export MATLAB);
      esto es el formato de intercambio interno.
"""

import json
import logging
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# Archivo único de datos: cada lectura capturada se apendiza aquí.
DATA_PATH = (Path(__file__).resolve().parents[2]
             / "data" / "readings_local.jsonl")


class LocalStore:
    """Almacén persistente en disco (append-only JSONL)."""

    def __init__(self, path: Path = DATA_PATH):
        self._path = path
        self._path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def path(self) -> Path:
        return self._path

    def is_empty(self) -> bool:
        return not self._path.exists() or self._path.stat().st_size == 0

    def count(self) -> int:
        """Cuántas lecturas hay guardadas en el archivo."""
        if not self._path.exists():
            return 0
        with self._path.open("r", encoding="utf-8") as fh:
            return sum(1 for line in fh if line.strip())

    def append_many(self, docs: list[dict], silent: bool = False) -> int:
        """Vuelca documentos al archivo (datetime -> ISO string)."""
        if not docs:
            return 0
        with self._path.open("a", encoding="utf-8") as fh:
            for doc in docs:
                fh.write(json.dumps(doc, default=self._ser) + "\n")
            fh.flush()
        if silent:
            logger.debug("%d lecturas -> %s", len(docs), self._path)
        else:
            logger.info("%d lecturas guardadas en %s",
                        len(docs), self._path)
        return len(docs)

    def read_all(self) -> list[dict]:
        """Lee todas las lecturas (timestamp de vuelta a datetime)."""
        docs: list[dict] = []
        if not self._path.exists():
            return docs
        with self._path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    doc = json.loads(line)
                    ts = doc.get("timestamp")
                    if isinstance(ts, str):
                        doc["timestamp"] = datetime.fromisoformat(ts)
                    docs.append(doc)
                except (ValueError, KeyError) as exc:
                    logger.warning("Línea corrupta en %s: %s",
                                   self._path, exc)
        return docs

    def clear(self) -> None:
        """Borra el archivo de datos."""
        try:
            self._path.unlink(missing_ok=True)
        except OSError as exc:
            logger.error("No se pudo borrar %s: %s", self._path, exc)

    @staticmethod
    def _ser(obj):
        if isinstance(obj, datetime):
            return obj.isoformat()
        raise TypeError(f"No serializable a JSON: {type(obj)}")
