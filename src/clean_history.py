"""Respalda el histórico OBD-II al Escritorio y lo deja vacío.

Pensado para arrancar una captura limpia de OTRO motor. Crea una carpeta
`backup_obd2_AAAAMMDD_HHMMSS` en el Escritorio con:

    - readings_local.jsonl     histórico completo de lecturas
    - *.csv                    exportaciones del dashboard
    - obd.csv + OBDReplay.fmu  dataset y FMU del simulador

Después borra el archivo de datos y los CSV exportados. El dataset del
simulador se respalda pero NO se borra (el FMU actual seguirá funcionando
hasta regenerarlo con los datos del nuevo motor).

    python -m src.clean_history
"""

import logging
import shutil
from datetime import datetime
from pathlib import Path

from src.config.settings import load_settings
from src.repositories.local_store import DATA_PATH

ROOT = Path(__file__).resolve().parents[1]
DASH_EXPORTS = ROOT.parent / "obd2_dashboard" / "exports"
SIM_DATA = ROOT.parent / "obd2_simulacion" / "fmu_work" / "obd_replay" / "resources" / "obd.csv"
FMU = ROOT.parent / "obd2_simulacion" / "OBDReplay.fmu"


def _backup_files(backup: Path, data_file: Path,
                  logger: logging.Logger) -> None:
    """Copia al respaldo el archivo de datos y los artefactos derivados."""
    sources = [
        data_file,
        *sorted(DASH_EXPORTS.glob("*.csv")),
        SIM_DATA,
        FMU,
    ]
    for src in sources:
        if src.exists():
            shutil.copy2(src, backup / src.name)
            logger.info("Copiado: %s", src)


def main() -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(levelname)s %(message)s")
    logger = logging.getLogger("clean_history")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = Path.home() / "Desktop" / f"backup_obd2_{stamp}"
    backup.mkdir(parents=True, exist_ok=True)
    logger.info("Respaldo en: %s", backup)

    settings = load_settings()
    data_file = settings.local_data_file or DATA_PATH

    # 1) Copiar ANTES de borrar nada.
    _backup_files(backup, data_file, logger)

    # 2) Vaciar el archivo de datos y los CSV exportados.
    data_file.unlink(missing_ok=True)
    for csv in DASH_EXPORTS.glob("*.csv"):
        csv.unlink()
    logger.info("Archivo de datos y CSV vaciados.")

    logger.info("Listo: histórico vacío para el nuevo motor.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
