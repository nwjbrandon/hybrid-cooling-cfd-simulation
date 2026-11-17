"""Design questions answered with several runs (part 09).

Usage, in the container:

- `python -m simulation.sweep run SWEEP.yaml`: a base room and scenario, and
  values for one or two scenario inputs; every point is an ordinary run.
- `python -m simulation.sweep minimum ROOM [--scenario NAME]`: the lowest supply
  flow that still passes (below), bracketed with the instant estimate and then
  bisected with CFD in at most `--runs` runs.
- `python -m simulation.sweep fan-first ROOM`: 24 °C with the fans off against
  26.5 °C with them on [Kent23, Tartarini26], each run with its supply
  temperature solved for the target (`target_room_c`).

A sweep file:

```yaml
room: office-level-6        # an id from rooms/, or a path
scenario: reduced-supply    # optional: a named scenario of the room
mesh: coarse
vary:                       # one or two scenario inputs
  supply_flow_m3_h: [1800, 2300, 2780]
  fans_on: [0, 4]
```

Results go to `runs/sweeps/<name>-<time>.json`: each point's inputs, run id,
traffic lights and the headline numbers.

**Passing, for the minimum supply** (our criterion): occupied mean at or
below 26 °C, mean ASHRAE PMV at or below +0.5, and no diffuser or fan check
red. Less supply only makes a room warmer, so the answer can be bisected. The
fan energy saved is 1 - (Q_min / Q)^3, for a fixed duct system [part 09].
"""

import argparse
import itertools
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ruamel.yaml import YAML

from simulation.constants import TARGET_ROOM_C
from simulation.energy_balance import zone_energy_balance
from simulation.loads import resolve_loads
from simulation.room import Room, Scenario

VARIABLE_INPUTS = {
    "supply_flow_m3_h",
    "supply_c",
    "fans_on",
    "fan_flow_m3_h",
    "fan_speed",
    "target_room_c",
    "people",
}
FAN_FIRST = {"fans_off": 24.0, "fans_on": 26.5}
"""The fan-first preset's targets, °C [Kent23]."""
MAX_BISECTION_RUNS = 5
FLOW_TOLERANCE = 0.05
"""Bisection stops when the bracket is within 5 % of the upper flow."""
WARM_PMV = 0.5

Runner = Callable[[Room, Scenario, str, str], dict]
"""(room, scenario, mesh, label) -> the run's summary, with `run` set to its id."""


@dataclass
class Point:
    """One run of a sweep: its inputs and what it gave."""

    inputs: dict
    summary: dict = field(default_factory=dict)

    def result(self) -> dict:
        """Return the point's headline numbers for the sweep file."""
        s = self.summary
        occupied = s.get("occupied", {})
        checks = s.get("checks", [])
        return {
            "inputs": self.inputs,
            "run": s.get("run"),
            "occupied_c": occupied.get("air_c", {}).get("mean"),
            "pmv_adjusted": occupied.get("pmv_adjusted", {}).get("mean"),
            "set_c": (s.get("metrics") or {}).get("set_c", {}).get("mean"),
            "checks": {c["name"]: c["status"] for c in checks},
            "passes": passes(s),
        }


def passes(summary: dict) -> bool:
    """Return whether a run passes for the minimum-supply finder (see above)."""
    occupied = summary["occupied"]
    devices_red = any(
        c["status"] == "red" and c["kind"] in ("diffuser", "fan")
        for c in summary.get("checks", [])
    )
    return (
        occupied["air_c"]["mean"] <= TARGET_ROOM_C
        and occupied["pmv_adjusted"]["mean"] <= WARM_PMV
        and not devices_red
    )


def expand(vary: dict[str, list]) -> list[dict]:
    """Return every combination of the varied inputs."""
    unknown = set(vary) - VARIABLE_INPUTS
    if unknown:
        raise ValueError(f"Can't vary {', '.join(sorted(unknown))}")
    if not 1 <= len(vary) <= 2:
        raise ValueError("A sweep varies one or two inputs")
    names = list(vary)
    return [
        dict(zip(names, values, strict=True))
        for values in itertools.product(*(vary[n] for n in names))
    ]


def run_sweep(
    room: Room, scenario: Scenario, vary: dict[str, list], mesh: str, run: Runner
) -> list[Point]:
    """Run every point of a sweep and return them in order."""
    points = []
    for inputs in expand(vary):
        point = Point(inputs)
        label = ", ".join(f"{k} {v}" for k, v in inputs.items())
        point.summary = run(room, scenario.model_copy(update=inputs), mesh, label)
        points.append(point)
    return points


def estimate_lowest_flow(room: Room, scenario: Scenario) -> float:
    """Return the supply flow (m³/h) at which the estimate's room reaches 26 °C.

    The well-mixed room can't be cooler than the CFD's occupied zone on
    average for long, so CFD below this flow won't pass: it's the bracket's
    lower end. Found by bisection on the estimate (cheap).
    """
    low, high = 1.0, max(scenario.supply_flow_m3_h, 1.0)

    def room_c(flow: float) -> float:
        loads = resolve_loads(
            room, scenario.model_copy(update={"supply_flow_m3_h": flow})
        )
        return zone_energy_balance(loads).room_c

    if room_c(high) > TARGET_ROOM_C:
        return high
    for _ in range(60):
        middle = (low + high) / 2
        if room_c(middle) > TARGET_ROOM_C:
            low = middle
        else:
            high = middle
    return high


@dataclass
class MinimumSupply:
    """The minimum-supply finder's answer and the runs behind it."""

    current_m3_h: float
    estimate_m3_h: float
    minimum_m3_h: float | None
    points: list[Point]

    def fan_energy_saved_pct(self) -> float | None:
        """Return the supply fan's energy saved at the minimum, fan power ∝ flow³."""
        if self.minimum_m3_h is None or self.current_m3_h <= 0:
            return None
        return round(100 * (1 - (self.minimum_m3_h / self.current_m3_h) ** 3), 1)

    def as_dict(self) -> dict:
        """Return the answer as plain data."""
        return {
            "current_m3_h": self.current_m3_h,
            "estimate_lowest_m3_h": round(self.estimate_m3_h),
            "minimum_m3_h": None
            if self.minimum_m3_h is None
            else round(self.minimum_m3_h),
            "fan_energy_saved_pct": self.fan_energy_saved_pct(),
            "criterion": "occupied mean <= 26 °C, mean ASHRAE PMV <= +0.5, "
            "no diffuser or fan check red",
            "points": [p.result() for p in self.points],
        }


def minimum_supply(
    room: Room,
    scenario: Scenario,
    mesh: str,
    run: Runner,
    max_runs: int = MAX_BISECTION_RUNS,
) -> MinimumSupply:
    """Return the lowest supply flow that passes, in at most `max_runs` CFD runs.

    Bisected between the estimate's lowest flow and the scenario's flow.
    """
    current = scenario.supply_flow_m3_h
    low = estimate_lowest_flow(room, scenario)
    points: list[Point] = []

    def evaluate(flow: float) -> bool:
        point = Point({"supply_flow_m3_h": round(flow)})
        point.summary = run(
            room,
            scenario.model_copy(update={"supply_flow_m3_h": round(flow)}),
            mesh,
            f"supply {round(flow)} m³/h",
        )
        points.append(point)
        return passes(point.summary)

    if not evaluate(current):
        return MinimumSupply(current, low, None, points)
    high = current
    if low >= high:
        return MinimumSupply(current, low, high, points)
    if evaluate(low):
        return MinimumSupply(current, low, low, points)
    while len(points) < max_runs and (high - low) > FLOW_TOLERANCE * high:
        middle = (low + high) / 2
        if evaluate(middle):
            high = middle
        else:
            low = middle
    return MinimumSupply(current, low, high, points)


def fan_first(room: Room, scenario: Scenario, mesh: str, run: Runner) -> dict:
    """Return the fan-first pair: 24 °C with fans off against 26.5 °C with them on.

    Cooling is the sensible heat the supply removes, rho cp Q (T_exhaust -
    T_supply); SET is the occupied zone's mean standard effective temperature.
    """
    fans = len(room.fans)
    cases = {
        "fans_off": scenario.model_copy(
            update={"target_room_c": FAN_FIRST["fans_off"], "fans_on": 0}
        ),
        "fans_on": scenario.model_copy(
            update={"target_room_c": FAN_FIRST["fans_on"], "fans_on": fans}
        ),
    }
    result = {}
    for name, case in cases.items():
        summary = run(room, case, mesh, f"fan-first, {name.replace('_', ' ')}")
        estimate = summary.get("estimate", {})
        result[name] = {
            "target_room_c": case.target_room_c,
            "supply_c": estimate.get("supply_c"),
            "run": summary.get("run"),
            "occupied_c": summary["occupied"]["air_c"]["mean"],
            "set_c": (summary.get("metrics") or {}).get("set_c", {}).get("mean"),
            "pmv_adjusted": summary["occupied"]["pmv_adjusted"]["mean"],
            "cooling_w": summary["energy"]["removed_w"],
        }
    off, on = result["fans_off"], result["fans_on"]
    fan_power = sum(f.power_w for f in room.fans)
    result["difference"] = {
        "cooling_saved_w": off["cooling_w"] - on["cooling_w"],
        "fan_power_w": fan_power,
        "set_c": None
        if off["set_c"] is None or on["set_c"] is None
        else round(on["set_c"] - off["set_c"], 2),
    }
    return result


_LAST_RUN: dict[tuple[str, str], str] = {}
"""The last finished run per room and mesh: the next point starts from it."""


def cfd_runner(room: Room, scenario: Scenario, mesh: str, label: str) -> dict:
    """Run one point as an ordinary run here, and return its summary.

    Each point after the first starts from the previous point's result on the
    same room and mesh (a warm start, part 12); a point whose mesh differs (fans
    switched off remove their hubs) starts cold, as the run's summary says.
    """
    from simulation.case.__main__ import _default_cores
    from simulation.case.run_simulation import run_simulation
    from simulation.runs import (
        RunRequest,
        create_run,
        read_status,
        read_summary,
        run_folder,
    )

    request = RunRequest(
        room=room,
        scenario=scenario,
        mesh=mesh,
        scenario_name=label,
        warm_start_from=_LAST_RUN.get((room.id, mesh)),
    )
    status = create_run(request, state="running")
    folder = run_folder(status.id)
    print(f"Run {status.id}: {label}", flush=True)
    run_simulation(folder, _default_cores())
    final = read_status(folder)
    if final.state != "succeeded":
        raise SystemExit(f"Run {status.id} failed:\n{final.error}")
    _LAST_RUN[(room.id, mesh)] = status.id
    return read_summary(folder) | {"run": status.id}


def _load(room_arg: str, scenario_name: str | None) -> tuple[Room, Scenario]:
    from simulation.room_source import resolve_file
    from simulation.rooms import ROOM_SUFFIXES, ROOMS_DIR, find_resolved

    path = Path(room_arg)
    if path.suffix in ROOM_SUFFIXES:
        library = ROOMS_DIR if path.resolve().is_relative_to(ROOMS_DIR) else path.parent
        resolved = resolve_file(path, library=library)
    else:
        resolved = find_resolved(room_arg)
    if scenario_name:
        named = resolved.find_scenario(scenario_name)
        return named.room or resolved.room, named.scenario
    return resolved.room, resolved.scenario


def _save(name: str, data: dict) -> Path:
    from simulation.runs import runs_dir_or_default

    folder = runs_dir_or_default(None) / "sweeps"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    path = folder / f"{name}-{stamp}.json"
    path.write_text(json.dumps(data, indent=2))
    return path


def main() -> None:
    """Run a sweep, the minimum-supply finder or the fan-first pair."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    sweep = commands.add_parser("run", help="Run a sweep file")
    sweep.add_argument("file", type=Path)
    for name in ("minimum", "fan-first"):
        command = commands.add_parser(name)
        command.add_argument("room")
        command.add_argument("--scenario")
        command.add_argument("--mesh", default="coarse")
        if name == "minimum":
            command.add_argument("--runs", type=int, default=MAX_BISECTION_RUNS)
    args = parser.parse_args()
    if args.command == "run":
        spec = YAML(typ="safe").load(args.file.read_text())
        room, scenario = _load(str(spec["room"]), spec.get("scenario"))
        points = run_sweep(
            room, scenario, spec["vary"], spec.get("mesh", "coarse"), cfd_runner
        )
        data = {"sweep": args.file.stem, "points": [p.result() for p in points]}
        name = args.file.stem
    elif args.command == "minimum":
        room, scenario = _load(args.room, args.scenario)
        found = minimum_supply(room, scenario, args.mesh, cfd_runner, args.runs)
        data = {"room": room.id, **found.as_dict()}
        name = f"{room.id}-minimum"
    else:
        room, scenario = _load(args.room, args.scenario)
        data = {"room": room.id, **fan_first(room, scenario, args.mesh, cfd_runner)}
        name = f"{room.id}-fan-first"
    path = _save(name, data)
    print(json.dumps(data, indent=2))
    print(f"Saved {path}")


if __name__ == "__main__":
    main()
