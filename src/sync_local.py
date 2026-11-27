"""Muestra un resumen del archivo de datos local y permite exportarlo.

    python -m src.sync_local             # resumen: lecturas, sesiones, PIDs
    python -m src.sync_local --csv out.csv   # exporta a CSV ancho

El archivo fuente es data/readings_local.jsonl (o LOCAL_DATA_FILE).
"""

import argparse
import csv
import logging
from collections import defaultdict
from pathlib import Path

from src.config.settings import load_settings
from src.repositories.local_repository import LocalReadingRepository


def _summarize(docs: list[dict], logger: logging.Logger) -> None:
    sessions = defaultdict(int)
    pids: set[str] = set()
    for doc in docs:
        sessions[doc.get("session_id", "?")] += 1
        pids.update(doc.get("readings", {}).keys())
    logger.info("%d lecturas en %d sesiones.", len(docs), len(sessions))
    for sid, n in sessions.items():
        logger.info("  sesión %s: %d lecturas", sid, n)
    logger.info("PIDs vistos: %s", ", ".join(sorted(pids)) or "(ninguno)")


def _export_csv(docs: list[dict], out: Path,
                logger: logging.Logger) -> None:
    pids = sorted({p for d in docs for p in d.get("readings", {})})
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["timestamp", "session_id", "vehicle_id", *pids])
        for d in docs:
            w.writerow([
                d.get("timestamp"),
                d.get("session_id"),
                d.get("vehicle_id"),
                *[d.get("readings", {}).get(p, "") for p in pids],
            ])
    logger.info("Exportado: %s (%d filas, %d PIDs)", out, len(docs), len(pids))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Resumen/export del archivo de datos local.")
    parser.add_argument("--csv", type=Path, default=None,
                        help="ruta de salida para exportar a CSV")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(levelname)s %(message)s")
    logger = logging.getLogger("data_info")

    settings = load_settings()
    repo = LocalReadingRepository(settings.local_data_file)
    docs = repo.read_all()
    if not docs:
        logger.info("No hay lecturas en %s.", settings.local_data_file)
        return 0
    _summarize(docs, logger)
    if args.csv:
        _export_csv(docs, args.csv, logger)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
