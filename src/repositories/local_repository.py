"""
Repositorio de persistencia local (sin base de datos externa).

Guarda todas las lecturas OBD en `data/readings_local.jsonl` en formato
JSON Lines (una lectura por línea). Expone la interfaz que espera el
servicio de captura (buffer + flush por lotes):

    ping / add_to_buffer / buffer_size / flush / read_all / delete_all / close

Patrón: Repository — el servicio de captura trabaja con documentos dict
y no conoce detalles del formato de archivo.
"""

import logging
from pathlib import Path

from src.repositories.local_store import DATA_PATH, LocalStore

logger = logging.getLogger(__name__)


class LocalReadingRepository:
    """Guarda lecturas OBD en un archivo JSONL local."""

    def __init__(self, path: Path = DATA_PATH):
        """
        Args:
            path: archivo de datos. Por defecto `data/readings_local.jsonl`.
        """
        self._store = LocalStore(path)
        self._buffer: list[dict] = []

    # ------------------------------------------------------------------
    # Conexión / setup
    # ------------------------------------------------------------------
    def ping(self) -> bool:
        """
        Verifica que el directorio de datos existe y es escribible.

        Returns:
            True si se pudo crear y borrar un archivo de prueba.
        """
        try:
            self._store.path.parent.mkdir(parents=True, exist_ok=True)
            probe = self._store.path.parent / ".write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            logger.info("Almacenamiento local OK: %s", self._store.path)
            return True
        except OSError as exc:
            logger.error("No se puede escribir en %s: %s",
                         self._store.path.parent, exc)
            return False

    def verify_write_access(self) -> bool:
        """Alias de ping() para el diagnóstico de check_setup."""
        return self.ping()

    # ------------------------------------------------------------------
    # Escritura
    # ------------------------------------------------------------------
    def add_to_buffer(self, document: dict) -> None:
        """Acumula un documento en memoria. Usa `flush()` para guardarlo."""
        self._buffer.append(document)

    def buffer_size(self) -> int:
        """Número de documentos pendientes de escribir a disco."""
        return len(self._buffer)

    def flush(self) -> int:
        """
        Escribe el buffer al archivo JSONL.

        Returns:
            Cantidad de documentos escritos (0 si falló la escritura).
        """
        if not self._buffer:
            return 0
        try:
            n = self._store.append_many(self._buffer, silent=True)
            self._buffer.clear()
            return n
        except OSError as exc:
            logger.error("No se pudo escribir en %s: %s",
                         self._store.path, exc)
            return 0

    # ------------------------------------------------------------------
    # Respaldo / limpieza del histórico
    # ------------------------------------------------------------------
    def read_all(self) -> list[dict]:
        """Devuelve TODAS las lecturas del archivo (para respaldo)."""
        return self._store.read_all()

    def count(self) -> int:
        """Cuántas lecturas hay guardadas en el archivo."""
        return self._store.count()

    def delete_all(self) -> int:
        """
        Elimina TODAS las lecturas del archivo de datos.

        Returns:
            Cantidad de lecturas borradas.
        """
        n = self._store.count()
        self._store.clear()
        logger.info("%d lecturas eliminadas de %s.", n, self._store.path)
        return n

    # ------------------------------------------------------------------
    # Cierre
    # ------------------------------------------------------------------
    def close(self) -> None:
        """Vacía el buffer pendiente a disco."""
        self.flush()
        logger.info("Almacenamiento local cerrado.")
