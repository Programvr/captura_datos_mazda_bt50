"""
Gráficas en tiempo real sobre data/readings_local.jsonl.

Ejecutar desde la raíz del proyecto (en otra terminal, junto a la captura):

    python -m src.live_plots                          # PIDs por defecto
    python -m src.live_plots --pids rpm,speed         # elegir PIDs
    python -m src.live_plots --window 300             # últimos 5 minutos
    python -m src.live_plots --list                   # ver PIDs disponibles

El módulo hace "tail" incremental del archivo JSONL: solo lee las líneas
nuevas en cada refresco, así que funciona igual mientras `src.main` está
escribiendo o para revisar una captura ya terminada.
"""

import argparse
import json
import logging
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation

from src.config.settings import load_settings

logger = logging.getLogger(__name__)

# PIDs graficados por defecto si no se pasa --pids (se omiten los que no
# existan en el archivo).
_DEFAULT_PIDS = ("rpm", "speed", "coolant_temp", "engine_load",
                 "throttle_pos", "maf")

# Segundos entre refrescos de la figura y del tail del archivo.
_REFRESH_MS = 1000


class JsonlTail:
    """Lector incremental del archivo JSONL.

    Mantiene el offset de lectura: cada llamada a `read_new()` devuelve
    solo los documentos escritos desde la última vez. Tolera líneas
    truncadas (una escritura a medias se reintenta en el siguiente ciclo).
    """

    def __init__(self, path: Path):
        self._path = path
        self._offset = 0

    def read_new(self) -> list[dict]:
        if not self._path.exists():
            return []
        docs: list[dict] = []
        with self._path.open("r", encoding="utf-8") as fh:
            fh.seek(self._offset)
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    # Línea a medias (flush pendiente): se descarta ahora;
                    # si quedó completa, la próxima pasada la lee bien.
                    continue
                ts = d.get("timestamp")
                if isinstance(ts, str):
                    try:
                        d["timestamp"] = datetime.fromisoformat(ts)
                    except ValueError:
                        continue
                if isinstance(d.get("timestamp"), datetime):
                    docs.append(d)
            self._offset = fh.tell()
        return docs


def discover_pids(path: Path) -> dict[str, str]:
    """PIDs numéricos vistos en el archivo -> su unidad más reciente."""
    found: dict[str, str] = {}
    if not path.exists():
        return found
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            units = d.get("units") or {}
            for name, val in (d.get("readings") or {}).items():
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    found[name] = units.get(name, "")
    return found


class LivePlotter:
    """Figura matplotlib con un subplot por PID, refrescada en vivo."""

    def __init__(self, path: Path, pids: list[str], window_seconds: float,
                 session_id: str | None):
        self._tail = JsonlTail(path)
        self._window = timedelta(seconds=window_seconds)
        self._session_id = session_id  # None = auto (última sesión vista)
        # (timestamp, {pid: valor}) — deques acotados por la ventana.
        self._points: deque[tuple[datetime, dict[str, float]]] = deque()
        self._units: dict[str, str] = {}

        n = len(pids)
        # Hasta 8 PIDs: una columna alta. Con más: grilla de 4 columnas
        # (--pids all mete ~40 subplots, imposible en vertical).
        cols = 1 if n <= 8 else 4
        rows = -(-n // cols)  # ceil
        if cols == 1:
            figsize = (10, max(2.2 * rows, 3))
        else:
            figsize = (4.4 * cols, 1.7 * rows)
        self._fig, axes = plt.subplots(
            rows, cols, sharex=True, figsize=figsize, squeeze=False)
        self._fig.canvas.manager.set_window_title("OBD-II en tiempo real")
        self._fig.suptitle(path.name, fontsize=9, color="gray")

        flat = axes.flat
        self._series: dict[str, dict] = {}
        label_size = 9 if cols == 1 else 7
        for ax, pid in zip(flat, pids):
            line, = ax.plot([], [], lw=1.0, color="tab:blue")
            val_text = ax.text(
                0.98, 0.82, "", transform=ax.transAxes, ha="right",
                fontsize=label_size, weight="bold")
            ax.grid(True, alpha=0.3)
            ax.set_ylabel(pid, fontsize=label_size)
            ax.tick_params(labelsize=label_size)
            self._series[pid] = {"ax": ax, "line": line, "text": val_text}
        for ax in list(flat)[n:]:  # celdas sobrantes de la grilla
            ax.set_visible(False)
        for ax in flat:
            ax.xaxis.set_major_formatter(
                mdates.DateFormatter("%H:%M:%S"))
        self._fig.autofmt_xdate()
        self._fig.tight_layout(rect=(0, 0, 1, 0.96))

    # ------------------------------------------------------------------
    def _ingest(self, doc: dict) -> None:
        ts: datetime = doc["timestamp"]
        if self._session_id is None:
            self._session_id = doc.get("session_id")
        elif doc.get("session_id") != self._session_id:
            return  # solo la sesión elegida/auto-detectada
        self._units.update(doc.get("units") or {})
        self._points.append((ts, dict(doc.get("readings") or {})))

    def _trim(self, now: datetime) -> None:
        ref = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        cutoff = ref - self._window
        while self._points and (
                self._points[0][0].replace(tzinfo=ref.tzinfo) < cutoff):
            self._points.popleft()

    def _redraw(self, _frame):
        for doc in self._tail.read_new():
            self._ingest(doc)
        if self._points:
            self._trim(self._points[-1][0])

        for pid, s in self._series.items():
            xs = [t for t, r in self._points
                  if isinstance(r.get(pid), (int, float))]
            ys = [r[pid] for t, r in self._points
                  if isinstance(r.get(pid), (int, float))]
            s["line"].set_data(mdates.date2num(xs), ys)
            ax = s["ax"]
            ax.relim()
            ax.autoscale_view()
            if ys:
                unit = self._units.get(pid, "")
                s["text"].set_text(f"{ys[-1]:.1f} {unit}")
                ax.set_ylabel(f"{pid} [{unit}]" if unit else pid,
                              fontsize=9)
        if self._points:
            t0, t1 = self._points[0][0], self._points[-1][0]
            for s in self._series.values():
                s["ax"].set_xlim(mdates.date2num(t0),
                                 mdates.date2num(t1) or 1)
        return [s["line"] for s in self._series.values()]

    def run(self) -> None:
        FuncAnimation(self._fig, self._redraw,
                      interval=_REFRESH_MS, cache_frame_data=False)
        plt.show()


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Gráficas OBD-II en tiempo real desde el JSONL local.")
    p.add_argument("--pids", default="",
                   help="PIDs separados por coma (default: los más comunes).")
    p.add_argument("--window", type=float, default=120,
                   help="Segundos visibles en el eje X (default: 120).")
    p.add_argument("--file", default="",
                   help="Ruta al JSONL (default: LOCAL_DATA_FILE del .env).")
    p.add_argument("--session", default="",
                   help="session_id a graficar (default: la última vista).")
    p.add_argument("--list", action="store_true",
                   help="Lista los PIDs disponibles en el archivo y sale.")
    return p.parse_args()


def main() -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s | %(levelname)-7s | %(message)s",
                        datefmt="%H:%M:%S")
    args = _parse_args()

    try:
        settings = load_settings()
    except ValueError as exc:
        logger.error("Error de configuración: %s", exc)
        return 1

    path = Path(args.file) if args.file else settings.local_data_file
    if not path.exists():
        logger.error("No existe el archivo de datos: %s", path)
        return 1

    available = discover_pids(path)
    if args.list:
        print(f"PIDs disponibles en {path}:")
        for name in sorted(available):
            print(f"  {name:<35} [{available[name]}]")
        return 0

    if args.pids.strip().lower() == "all":
        pids = sorted(available)
    elif args.pids:
        pids = [p.strip().lower() for p in args.pids.split(",") if p.strip()]
    else:
        pids = [p for p in _DEFAULT_PIDS if p in available]
        if not pids:  # ningún default: toma hasta 6 de los disponibles
            pids = sorted(available)[:6]
    missing = [p for p in pids if p not in available]
    if missing:
        logger.warning("PIDs sin datos aún (aparecerán si llegan): %s",
                       ", ".join(missing))
    if not pids:
        logger.error("No hay PIDs numéricos en %s. Usa --list para verlos.",
                     path)
        return 1

    logger.info("Graficando %s | ventana %.0fs | archivo %s",
                ", ".join(pids), args.window, path)
    LivePlotter(path, pids, args.window, args.session or None).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
