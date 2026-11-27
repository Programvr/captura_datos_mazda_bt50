"""Synthetic OBD-II dataset generator for the Chevrolet Corsa 1400.

Produces the same "wide CSV" the FMU in obd2_simulacion replays
(timestamp + one column per PID, lowercase names matching
OBDReading's readings dict):

    python -m src.generate_synthetic                    # data/obd_synthetic.csv
    python -m src.generate_synthetic --seconds 540 --dt 0.001
    # then, in obd2_simulacion:
    python build_fmu.py --source csv --csv <this csv>

The drive cycle is scripted but signals stay physically correlated:
throttle drives MAP/load, gear + speed drive RPM, coolant follows a
warm-up curve, O2 swings in closed loop once warm, fuel trims react to
load. Deterministic (--seed) so datasets are reproducible. Sampling
period is configurable (--dt, seconds); dynamics and noise are scaled
by dt so a 1 ms dataset behaves like the real engine, not a sped-up one.

Typical Corsa 1400 (1.4L 8V, ~60 kW) figures used: idle ~870 rpm,
warm coolant ~90 C, manifold vacuum ~35 kPa at idle, ~6k rpm redline.
"""

import argparse
import csv
import math
import random
from datetime import datetime, timedelta
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

# PID columns written to the CSV (names match the capture schema).
COLUMNS = [
    "rpm", "speed", "throttle_pos", "intake_pressure", "engine_load",
    "coolant_temp", "intake_temp", "maf", "timing_advance",
    "short_fuel_trim_1", "long_fuel_trim_1", "o2_b1s1", "o2_b1s2",
    "fuel_level", "fuel_rate", "elm_voltage",
]

# Drive cycle: (duration_s, target_speed_kph). A mixed city/route trip
# with a cold start, stop-and-go, a highway stretch and a cool-down idle.
CYCLE = [
    (60, 0),    # cold idle
    (40, 25),   # pull away, 1st-2nd
    (60, 40),   # city cruise
    (15, 0),    # stop light
    (45, 55),
    (25, 70),   # overtaking burst
    (60, 60),
    (15, 0),    # stop light
    (40, 35),   # school zone
    (80, 95),   # highway
    (40, 80),
    (30, 0),    # arrival, warm idle
    (30, 0),
]

IDLE_RPM = 870.0
MAX_RPM = 6000.0
# Approximate km/h per 1000 rpm for the Corsa 5-speed box, gears 1-5.
KPH_PER_KRPM = [0.0, 7.5, 14.0, 21.0, 29.0, 38.0]


def _gear_for(speed: float) -> int:
    if speed <= 0:
        return 0
    for g in range(1, 6):
        if speed < KPH_PER_KRPM[g] * 4.2:   # ~4200 rpm shift point
            return g
    return 5


def generate(seconds: float, dt: float, seed: int) -> list[dict]:
    rng = random.Random(seed)
    rows: list[dict] = []
    # Repeat the scripted cycle until it covers the requested length.
    phases: list[tuple[int, float]] = []
    while sum(d for d, _ in phases) < seconds:
        phases.extend(CYCLE)

    t = 0.0
    speed = 0.0
    coolant_ambient = 18.0
    coolant_target = 90.0
    coolant = coolant_ambient
    fuel_level = 62.0
    o2_phase = 0.0
    sqrt_dt = math.sqrt(dt)

    left = seconds
    for dur, target in phases:
        take = min(float(dur), left)
        if take <= 0:
            break
        left -= take
        for _ in range(max(1, round(take / dt))):
            # Speed chases the phase target with a first-order lag.
            # Process noise scales with sqrt(dt) so the integrated
            # wander is independent of the sampling period.
            speed += ((target - speed) * 0.06 * dt
                      + rng.gauss(0, 0.35) * sqrt_dt)
            speed = max(0.0, speed)
            accel = target - speed          # demand proxy for throttle

            # Throttle: idle ~12%, up to ~85% under hard demand.
            throttle = 12.0 + max(0.0, accel) * 1.6
            if target > 0 and speed > 0:
                throttle += 8.0             # cruise needs some throttle
            throttle = min(85.0, throttle) + rng.gauss(0, 0.8)
            throttle = max(0.0, throttle)

            # RPM from gear + speed; torque converter slip near stall.
            g = _gear_for(speed)
            if g == 0 or speed < 2.0:
                rpm = IDLE_RPM + rng.gauss(0, 12)
            else:
                rpm = speed / KPH_PER_KRPM[g] * 1000 + rng.gauss(0, 25)
                rpm = max(IDLE_RPM, min(MAX_RPM, rpm))

            # MAP: ~35 kPa at idle, up to ~96 kPa at wide-open throttle.
            intake_pressure = (35.0 + throttle * 0.62
                               + (rpm - IDLE_RPM) * -0.001
                               + rng.gauss(0, 0.6))
            intake_pressure = max(20.0, min(98.0, intake_pressure))

            # Engine load % roughly tracks MAP at the current rpm.
            engine_load = min(95.0, max(4.0,
                intake_pressure / 95.0 * 100.0
                * (rpm / 4500.0) + rng.gauss(0, 1.2)))

            # Coolant: exponential approach to 90 C with slight sag
            # at high load, then stable; falls slowly when parked warm.
            warming = coolant < coolant_target and speed + rpm > IDLE_RPM
            tau = 240.0 if warming else 900.0
            goal = coolant_target - (engine_load - 40.0) * 0.03
            coolant += ((goal - coolant) * dt / tau
                        + rng.gauss(0, 0.02) * sqrt_dt)

            # Intake air: ambient + engine-bay heat soak.
            intake_temp = (coolant_ambient + 3.0
                           + (coolant - coolant_ambient) * 0.12
                           - speed * 0.02 + rng.gauss(0, 0.15))

            # MAF g/s: idle ~2.5, scales with rpm*load (1.4L engine).
            maf = 2.5 + (rpm / 1000.0) * (engine_load / 100.0) * 8.0
            maf = max(1.8, maf) + rng.gauss(0, 0.08)

            # Timing advance: high at cruise light-load, low at idle,
            # pulled back at high load.
            timing = (15.0 + speed * 0.25 - engine_load * 0.12
                      + rng.gauss(0, 0.8))
            timing = max(-5.0, min(42.0, timing))

            # Fuel trims: LTFT settles slightly negative at cruise,
            # STFT oscillates +-4% in closed loop once warm.
            closed_loop = coolant > 75.0
            ltft = (-2.5 - engine_load * 0.02 + rng.gauss(0, 0.15)
                    if closed_loop else rng.gauss(0, 0.05))
            stft = (4.0 * math.sin(t * 0.9) + rng.gauss(0, 0.5)
                    if closed_loop else rng.gauss(0, 0.05))

            # O2 B1S1 swings 0.1-0.9 V in closed loop; B1S2 sits ~0.7 V.
            o2_phase += 0.9 * dt
            if closed_loop:
                o2_b1s1 = 0.45 + 0.38 * math.sin(o2_phase) \
                    + rng.gauss(0, 0.02)
            else:
                o2_b1s1 = 0.45 + rng.gauss(0, 0.01)
            o2_b1s2 = 0.7 + 0.05 * math.sin(o2_phase * 0.3) \
                + rng.gauss(0, 0.01)

            # Fuel rate L/h ≈ proportional to MAF (lambda ~1).
            fuel_rate = maf / 13.5 + rng.gauss(0, 0.03)
            fuel_level = max(5.0,
                             fuel_level - fuel_rate * dt / 3600.0 / 50.0)

            # Alternator/battery running voltage 13.6-14.4 with ripple.
            elm_voltage = (14.1 - (rpm < 1000) * 0.35
                           - engine_load * 0.002 + rng.gauss(0, 0.03))

            rows.append({
                "t_offset": t,
                "rpm": round(rpm, 1),
                "speed": round(speed, 1),
                "throttle_pos": round(throttle, 1),
                "intake_pressure": round(intake_pressure, 1),
                "engine_load": round(engine_load, 1),
                "coolant_temp": round(coolant, 1),
                "intake_temp": round(intake_temp, 1),
                "maf": round(maf, 2),
                "timing_advance": round(timing, 1),
                "short_fuel_trim_1": round(stft, 1),
                "long_fuel_trim_1": round(min(10.0, max(-10.0, ltft)), 1),
                "o2_b1s1": round(min(1.27, max(0.0, o2_b1s1)), 2),
                "o2_b1s2": round(min(1.27, max(0.0, o2_b1s2)), 2),
                "fuel_level": round(fuel_level, 1),
                "fuel_rate": round(fuel_rate, 2),
                "elm_voltage": round(elm_voltage, 2),
            })
            t += dt
    return rows


def write_csv(rows: list[dict], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    start = datetime(2026, 1, 5, 8, 0, 0)      # fixed trip start
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["timestamp", *COLUMNS])
        for r in rows:
            ts = start + timedelta(seconds=r["t_offset"])
            w.writerow([ts.isoformat(sep=" "),
                        *[r[c] for c in COLUMNS]])
    print(f"Wrote {out_path} ({len(rows)} rows, "
          f"{len(COLUMNS)} PIDs)")


def main() -> None:
    p = argparse.ArgumentParser(
        description="Synthetic Corsa 1400 OBD-II dataset generator.")
    p.add_argument("--seconds", type=float, default=540.0,
                   help="dataset length in seconds (default: 540)")
    p.add_argument("--dt", type=float, default=0.001,
                   help="sampling period in seconds (default: 0.001)")
    p.add_argument("--seed", type=int, default=1400,
                   help="RNG seed for reproducibility (default: 1400)")
    p.add_argument("--out", type=Path,
                   default=DATA_DIR / "obd_synthetic.csv",
                   help="output CSV path")
    args = p.parse_args()
    if args.dt <= 0:
        p.error("--dt must be > 0")
    rows = generate(args.seconds, args.dt, args.seed)
    write_csv(rows, args.out)


if __name__ == "__main__":
    main()
