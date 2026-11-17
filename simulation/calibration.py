"""Calibrate a room against sensor readings (part 09, C54).

1. Read logger readings: CSV with `time, x, y, z, T` and optional `sensor`, `RH`
   and `speed` columns; each sensor's readings are averaged (a steady run is
   compared with the steady part of a log).
2. Compare each sensor with the run's air at its point, from the run's final
   volume (`volume.bin.gz`): the cell that holds the point, or the nearest air
   cell when the point is in a wall or obstacle.
3. Tune a few uncertain inputs, scenario fields such as the supply temperature
   and flow, the gains or the outdoor temperature, to minimise the squared
   error: Gauss-Newton, each step's slopes from one extra CFD run per input
   (finite differences), within each input's bounds. The surrogate (below,
   `simulation.surrogate`) can stand in for CFD once one exists for the room.
4. Write the calibrated values as a named scenario for the room file, with a
   comment naming the dataset and date.

Calibrated twins reached 0.75-0.81 °C mean error on two data halls [Kalibre20].
No measured data from a real room exists yet (progress, To verify), so this is
checked on synthetic readings and on a CFD run standing in for the room.
"""

import argparse
import csv
import io
import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

import numpy as np

from simulation.case.volume_file import Volume, read_volume

VOLUME_FILE = "volume.bin.gz"


@dataclass(frozen=True)
class Sensor:
    """A logger's position and its mean readings."""

    name: str
    point: tuple[float, float, float]
    temperature_c: float
    speed_m_s: float | None = None
    readings: int = 1


@dataclass(frozen=True)
class Parameter:
    """A scenario input to tune: where to start, how far to step, its bounds."""

    name: str
    start: float
    step: float
    low: float = -math.inf
    high: float = math.inf


@dataclass
class Calibration:
    """The tuned inputs and how the error fell."""

    values: dict[str, float]
    errors_k: list[float]
    """Root-mean-square temperature error after each step, K."""
    runs: int
    comparison: list[dict] = field(default_factory=list)


def read_sensors(text: str) -> list[Sensor]:
    """Return each sensor's mean readings from a logger CSV.

    Raises:
        ValueError: A required column is missing or a value isn't a number.
    """
    rows = list(csv.DictReader(io.StringIO(text.strip())))
    if not rows:
        raise ValueError("no readings")
    columns = {c.strip().lower() for c in rows[0]}
    missing = {"x", "y", "z", "t"} - columns
    if missing:
        raise ValueError(f"missing columns: {', '.join(sorted(missing))}")
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        row = {k.strip().lower(): (v or "").strip() for k, v in row.items()}
        try:
            point = (float(row["x"]), float(row["y"]), float(row["z"]))
        except ValueError as error:
            raise ValueError(f"not a number in {row}") from error
        groups[(row.get("sensor") or "", point)].append(row)
    sensors = []
    for index, ((name, point), readings) in enumerate(groups.items()):
        temps = [float(r["t"]) for r in readings]
        speeds = [float(r["speed"]) for r in readings if r.get("speed")]
        sensors.append(
            Sensor(
                name=name or f"sensor {index + 1}",
                point=point,
                temperature_c=float(np.mean(temps)),
                speed_m_s=float(np.mean(speeds)) if speeds else None,
                readings=len(readings),
            )
        )
    return sensors


def sample(volume: Volume, point: tuple[float, float, float]) -> tuple[float, float]:
    """Return the air temperature and speed at a point (the nearest air cell)."""
    nx, ny, nz = volume.shape
    idx = [
        int(np.clip(np.searchsorted(lines, p) - 1, 0, n - 1))
        for lines, p, n in zip(
            (volume.x, volume.y, volume.z), point, (nx, ny, nz), strict=True
        )
    ]
    temps = volume.temperature_c.reshape(nz, ny, nx)
    for reach in range(0, 4):
        best = None
        for k in range(max(idx[2] - reach, 0), min(idx[2] + reach + 1, nz)):
            for j in range(max(idx[1] - reach, 0), min(idx[1] + reach + 1, ny)):
                for i in range(max(idx[0] - reach, 0), min(idx[0] + reach + 1, nx)):
                    if math.isnan(temps[k, j, i]):
                        continue
                    centre = (
                        (volume.x[i] + volume.x[i + 1]) / 2,
                        (volume.y[j] + volume.y[j + 1]) / 2,
                        (volume.z[k] + volume.z[k + 1]) / 2,
                    )
                    distance = math.dist(centre, point)
                    if best is None or distance < best[0]:
                        best = (distance, k, j, i)
        if best is not None:
            _, k, j, i = best
            label = i + nx * (j + ny * k)
            speed = float(np.linalg.norm(volume.velocity[label]))
            return float(temps[k, j, i]), speed
    raise ValueError(f"no air near {point}")


def compare(sensors: list[Sensor], volume: Volume) -> list[dict]:
    """Return each sensor against the run: measured, simulated and the error."""
    rows = []
    for sensor in sensors:
        simulated, speed = sample(volume, sensor.point)
        rows.append(
            {
                "sensor": sensor.name,
                "point": sensor.point,
                "measured_c": round(sensor.temperature_c, 2),
                "simulated_c": round(simulated, 2),
                "error_k": round(simulated - sensor.temperature_c, 2),
                **(
                    {
                        "measured_m_s": round(sensor.speed_m_s, 3),
                        "simulated_m_s": round(speed, 3),
                    }
                    if sensor.speed_m_s is not None
                    else {}
                ),
            }
        )
    return rows


def rms(rows: list[dict]) -> float:
    """Return the root-mean-square temperature error of a comparison, K."""
    return float(np.sqrt(np.mean([r["error_k"] ** 2 for r in rows])))


def calibrate(
    sensors: list[Sensor],
    parameters: list[Parameter],
    simulate: Callable[[dict[str, float]], Volume],
    steps: int = 3,
    tolerance_k: float = 0.05,
) -> Calibration:
    """Tune the parameters so the simulated air matches the sensors.

    `simulate` runs the room with the given values (CFD, or a surrogate) and
    returns its volume. Each step costs one run per parameter plus one; no
    values are run twice.
    """
    names = [p.name for p in parameters]
    values = np.array([p.start for p in parameters], dtype=float)
    low = np.array([p.low for p in parameters])
    high = np.array([p.high for p in parameters])
    measured = np.array([s.temperature_c for s in sensors])

    volumes: dict[tuple, Volume] = {}

    def residual(vector: np.ndarray) -> np.ndarray:
        key = tuple(np.round(vector, 9))
        if key not in volumes:
            volumes[key] = simulate(dict(zip(names, vector.tolist(), strict=True)))
        volume = volumes[key]
        return np.array([sample(volume, s.point)[0] for s in sensors]) - measured

    current = residual(values)
    errors = [float(np.sqrt(np.mean(current**2)))]
    for _ in range(steps):
        jacobian = np.empty((len(sensors), len(parameters)))
        for j, parameter in enumerate(parameters):
            shifted = values.copy()
            shifted[j] += parameter.step
            jacobian[:, j] = (residual(shifted) - current) / parameter.step
        move, *_ = np.linalg.lstsq(jacobian, -current, rcond=None)
        candidate = np.clip(values + move, low, high)
        trial = residual(candidate)
        error = float(np.sqrt(np.mean(trial**2)))
        if error >= errors[-1]:
            break
        values, current = candidate, trial
        errors.append(error)
        if errors[-2] - error < tolerance_k:
            break
    final = volumes[tuple(np.round(values, 9))]
    return Calibration(
        values={n: round(float(v), 3) for n, v in zip(names, values, strict=True)},
        errors_k=[round(e, 3) for e in errors],
        runs=len(volumes),
        comparison=compare(sensors, final),
    )


def scenario_text(name: str, values: dict[str, float], dataset: str) -> str:
    """Return the calibrated scenario as lines for the room file's `scenarios:`."""
    settings = ", ".join(f"{k}: {v:g}" for k, v in values.items())
    today = date.today().isoformat()
    return f"  {name}: {{{settings}}}  # calibrated to {dataset}, {today}\n"


def main(argv: list[str] | None = None) -> int:
    """Compare a run with sensor readings, or calibrate a room with CFD."""
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("compare", help="Each sensor against a finished run")
    check.add_argument("run_dir", type=Path)
    check.add_argument("sensors", type=Path)
    tune = commands.add_parser("calibrate", help="Tune scenario inputs with CFD runs")
    tune.add_argument("room")
    tune.add_argument("sensors", type=Path)
    tune.add_argument(
        "--param",
        action="append",
        required=True,
        help="name:start:step[:low:high], e.g. supply_c:16:1:12:22",
    )
    tune.add_argument("--mesh", default="coarse")
    tune.add_argument("--cores", type=int, default=1)
    tune.add_argument("--steps", type=int, default=3)
    args = parser.parse_args(argv)
    sensors = read_sensors(args.sensors.read_text())
    if args.command == "compare":
        rows = compare(sensors, read_volume(args.run_dir / VOLUME_FILE))
        print(json.dumps({"rms_k": round(rms(rows), 3), "sensors": rows}, indent=2))
        return 0
    parameters = [_parameter(text) for text in args.param]
    result = calibrate(
        sensors, parameters, cfd_simulator(args.room, args.mesh, args.cores), args.steps
    )
    print(json.dumps(asdict(result), indent=2))
    print(scenario_text("calibrated", result.values, args.sensors.name))
    return 0


def _parameter(text: str) -> Parameter:
    parts = text.split(":")
    name, start, step = parts[0], float(parts[1]), float(parts[2])
    low = float(parts[3]) if len(parts) > 3 else -math.inf
    high = float(parts[4]) if len(parts) > 4 else math.inf
    return Parameter(name, start, step, low, high)


def cfd_simulator(room_id: str, mesh: str, cores: int) -> Callable[[dict], Volume]:
    """Return a simulator that runs the room in CFD with scenario changes."""
    from simulation.case.run_simulation import run_simulation
    from simulation.rooms import find_resolved
    from simulation.runs import RunRequest, create_run, read_status, run_folder

    resolved = find_resolved(room_id)

    def simulate(values: dict[str, float]) -> Volume:
        scenario = resolved.scenario.model_copy(update=values)
        request = RunRequest(room=resolved.room, scenario=scenario, mesh=mesh)
        status = create_run(request, state="running")
        folder = run_folder(status.id)
        run_simulation(folder, cores)
        final = read_status(folder)
        if final.state != "succeeded":
            raise RuntimeError(f"run {status.id} failed: {final.error}")
        return read_volume(folder / VOLUME_FILE)

    return simulate


if __name__ == "__main__":
    raise SystemExit(main())
