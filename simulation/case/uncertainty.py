"""Uncertainty bands: how much a room's answer moves with its uncertain inputs.

Usage: `python -m simulation.case.uncertainty ROOM [--samples 8] [--mesh coarse]`.

Boundary conditions, not turbulence models, dominate indoor CFD uncertainty
[ChenGorle22, Singh25]: measured diffuser flows in terminals were 10 to 34 %
off design [Soultanzadeh25]. This samples, by Latin hypercube:

- each diffuser's flow, ±20 % (±30 % with `--terminal`);
- people, lights and equipment heat, ±10 %;
- outdoor temperature, ±1 K, standing in for wall and glazing surface
  temperatures until walls carry heat (part 03).

Each sample is an ordinary run with its own replay. The report gives the mean
and spread of the occupied-zone results.
"""

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from simulation.case.run_simulation import run_simulation
from simulation.room import Room, Scenario
from simulation.room_source import ROOM_SUFFIXES
from simulation.rooms import find_room, load_room
from simulation.runs import RUNS_DIR, RunRequest, create_run, read_status, run_folder

FLOW_SPREAD = 0.2
TERMINAL_FLOW_SPREAD = 0.3
HEAT_SPREAD = 0.1
OUTDOOR_SPREAD_K = 1.0


def latin_hypercube(samples: int, dimensions: int, seed: int) -> np.ndarray:
    """Return `samples` points in [-1, 1]^dimensions, one per stratum on each axis."""
    rng = np.random.default_rng(seed)
    strata = (np.arange(samples)[:, None] + rng.random((samples, dimensions))) / samples
    for column in range(dimensions):
        strata[:, column] = rng.permutation(strata[:, column])
    return 2 * strata - 1


def sampled_inputs(
    room: Room, scenario: Scenario, samples: int, seed: int, flow_spread: float
) -> list[tuple[Room, Scenario, dict]]:
    """Return each sample's room, scenario and the factors that made it."""
    count = len(room.supplies)
    points = latin_hypercube(samples, count + 2, seed)
    cases = []
    for point in points:
        flow_factors = 1 + flow_spread * point[:count]
        heat_factor = 1 + HEAT_SPREAD * point[count]
        outdoor_shift = OUTDOOR_SPREAD_K * point[count + 1]
        supplies = [
            s.model_copy(update={"flow_m3_h": s.flow_m3_h * f})
            for s, f in zip(room.supplies, flow_factors, strict=True)
        ]
        sampled_room = room.model_copy(update={"supplies": supplies})
        sampled = scenario.model_copy(
            update={
                "supply_flow_m3_h": scenario.supply_flow_m3_h
                * float(
                    np.average(
                        flow_factors, weights=[s.flow_m3_h for s in room.supplies]
                    )
                ),
                "people": scenario.people,
                "watts_per_person": scenario.watts_per_person * heat_factor,
                "lights_w": scenario.lights_w * heat_factor,
                "equipment_w": scenario.equipment_w * heat_factor,
                "outdoor_c": scenario.outdoor_c + outdoor_shift,
            }
        )
        factors = {
            "flow_factors": [round(float(f), 4) for f in flow_factors],
            "heat_factor": round(float(heat_factor), 4),
            "outdoor_shift_k": round(float(outdoor_shift), 3),
        }
        cases.append((sampled_room, sampled, factors))
    return cases


def spread(summaries: list[dict]) -> dict:
    """Return the mean, min and max of the occupied-zone results across samples."""
    picks = {
        "occupied_air_c": lambda s: s["occupied"]["air_c"]["mean"],
        "occupied_speed_max_m_s": lambda s: s["occupied"]["speed_m_s"]["max"],
        "occupied_pmv_ashrae_mean": lambda s: s["occupied"]["pmv_adjusted"]["mean"],
        "pct_pmv_ashrae_within_0_5": lambda s: s["occupied"][
            "pct_pmv_adjusted_within_0_5"
        ],
        "exhaust_c": lambda s: s["exhaust_c"],
    }
    result = {}
    for name, pick in picks.items():
        values = np.array([pick(s) for s in summaries], dtype=float)
        result[name] = {
            "mean": round(float(values.mean()), 3),
            "min": round(float(values.min()), 3),
            "max": round(float(values.max()), 3),
            "std": round(float(values.std(ddof=1)) if len(values) > 1 else 0.0, 3),
        }
    return result


def main() -> None:
    """Run the samples and print the spread."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("room", help="Room id or path to a room file")
    parser.add_argument("--samples", type=int, default=8)
    parser.add_argument(
        "--mesh", choices=["coarse", "medium", "fine"], default="coarse"
    )
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--terminal", action="store_true", help="±30 % diffuser flows")
    parser.add_argument("--cores", type=int, default=os.cpu_count() or 1)
    args = parser.parse_args()
    if not 2 <= args.samples <= 32:
        raise SystemExit("Use 2 to 32 samples (8 to 16 is typical)")
    path = Path(args.room)
    room = load_room(path) if path.suffix in ROOM_SUFFIXES else find_room(args.room)
    flow_spread = TERMINAL_FLOW_SPREAD if args.terminal else FLOW_SPREAD
    cases = sampled_inputs(
        room, room.default_scenario(), args.samples, args.seed, flow_spread
    )
    runs, summaries = [], []
    for index, (sampled_room, scenario, factors) in enumerate(cases, start=1):
        request = RunRequest(
            room=sampled_room,
            scenario=scenario,
            mesh=args.mesh,
            scenario_name=f"uncertainty {index}/{len(cases)}",
        )
        status = create_run(request, state="running")
        folder = run_folder(status.id)
        print(f"Run {status.id}: sample {index} of {len(cases)} {factors}")
        run_simulation(folder, args.cores)
        if read_status(folder).state != "succeeded":
            print(f"  failed: {read_status(folder).error}")
            continue
        summaries.append(json.loads((folder / "summary.json").read_text()))
        runs.append({"id": status.id, **factors})
    report = {
        "room": room.id,
        "mesh": args.mesh,
        "runs": runs,
        "spread": spread(summaries),
    }
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    out = RUNS_DIR / f"uncertainty-{room.id}-{stamp}.json"
    out.write_text(json.dumps(report, indent=2))
    print(json.dumps(report["spread"], indent=2))
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
