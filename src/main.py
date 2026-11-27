"""
Punto de entrada de la aplicación.

Ejecutar desde la raíz del proyecto:

    python -m src.main

Flujo:
    1. Configura el logging.
    2. Carga settings desde .env.
    3. Lanza el CaptureService (bloqueante hasta Ctrl+C).
"""

import logging
import sys

from src.config.settings import load_settings
from src.services.capture_service import CaptureService


def configure_logging() -> None:
    """Logging con formato consistente para toda la app."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
    )


def main() -> int:
    configure_logging()
    logger = logging.getLogger("main")
    logger.info("=== Captura de datos OBD-II -> archivo local ===")

    try:
        settings = load_settings()
    except ValueError as exc:
        logger.error("Error de configuración: %s", exc)
        return 1

    CaptureService(settings).start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
