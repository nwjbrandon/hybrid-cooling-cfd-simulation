"""Check a library diffuser's simulated isothermal throw against its catalogue.

Part 07.

A catalogue throw is the distance from the diffuser's centre at which the jet's
fastest speed has fallen to a terminal velocity, measured isothermally in a big
room (ANSI/ASHRAE 70). This builds that test: one diffuser at the centre of a
ceiling with room to spare, supply air at room temperature and no heat, then
reads the fastest speed under the ceiling along each of the four throw
directions and finds where it crosses each terminal velocity.

    python -m simulation.throw_test titus-tms-600 257 --neck 250 [--mesh coarse]
"""

import argparse
import json
import math
import os
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from simulation.case.read_fields import latest_time_dir, read_internal_field
from simulation.case.write_case import plan_case
from simulation.library import catalogue_throw_m, find_item
from simulation.room import Room
from simulation.runs import RunRequest, read_request

RESULTS_DIR = Path(__file__).resolve().parent.parent / "validation" / "results"
HEIGHT_M = 3.0
CEILING_LAYER_M = 0.4
"""The jet is looked for this far under the ceiling."""


def throw_room(
    model: str,
    flow_l_s: float,
    neck_mm: int | None = None,
    effective_area_m2: float | None = None,
) -> Room:
    """Return a square, heat-free room with the diffuser at its ceiling's centre.

    Half the room's width is the catalogue's longest throw plus 3 m, so the
    walls don't turn the jet before it slows to the lowest terminal velocity.
    """
    longest = max(catalogue_throw_m(model, flow_l_s, neck_mm).values())
    half = math.ceil(longest + 3.0)
    face = find_item("diffusers", model).get("face_m") or [0.6, 0.6]
    width = 2 * half
    return Room.model_validate(
        {
            "id": f"throw-{model}",
            "name": f"Throw test: {model} at {flow_l_s:g} L/s",
            "footprint": [[0, 0], [width, 0], [width, width], [0, width]],
            "height_m": HEIGHT_M,
            "supplies": [
                {
                    "name": "Diffuser",
                    "model": model,
                    "centre": [half, half, HEIGHT_M],
                    "size": [face[0], face[1], 0],
                    "flow_m3_h": flow_l_s * 3.6,
                    "temperature_c": 24,
                }
                | (
                    {"effective_area_m2": effective_area_m2}
                    if effective_area_m2
                    else {}
                )
            ],
            # Low in a corner, out of the jets' way.
            "returns": [
                {"name": "Return", "centre": [0, 1, 0.3], "size": [0, 0.6, 0.4]}
            ],
        }
    )


def throws_from_speeds(
    distance: NDArray[np.float64],
    speed: NDArray[np.float64],
    velocities: list[float],
    start_m: float,
) -> dict[float, float | None]:
    """Return where the fastest speed first falls to each velocity beyond `start_m`.

    `distance` and `speed` are the fastest speed under the ceiling at each
    distance from the diffuser's centre, in increasing distance. Linear
    interpolation between points; None if it never falls that far.
    """
    keep = distance >= start_m
    distance, speed = distance[keep], speed[keep]
    result: dict[float, float | None] = {}
    for velocity in velocities:
        below = np.nonzero(speed < velocity)[0]
        if not len(below):
            result[velocity] = None
            continue
        k = int(below[0])
        if k == 0:
            result[velocity] = float(distance[0])
            continue
        d0, d1, s0, s1 = distance[k - 1], distance[k], speed[k - 1], speed[k]
        result[velocity] = float(d0 + (s0 - velocity) * (d1 - d0) / (s0 - s1))
    return result


def simulated_throws(run_dir: Path) -> dict:
    """Return the throw along each of the four directions and their mean."""
    request = read_request(run_dir)
    plan = plan_case(run_dir / "case", request.room, request.scenario, request.mesh)
    time_dir = latest_time_dir(plan.case_dir)
    cells = len(plan.selection.fluid)
    suffix = "Mean" if (time_dir / "UMean").exists() else ""
    speed = np.linalg.norm(read_internal_field(time_dir / f"U{suffix}", cells), axis=1)
    centres = plan.grid.centres()[plan.selection.fluid]
    supply = request.room.supplies[0]
    model = supply.model or ""
    velocities = find_item("diffusers", model)["terminal_velocities_m_s"]
    cx, cy, _ = supply.centre
    under = centres[:, 2] >= HEIGHT_M - CEILING_LAYER_M
    directions = {}
    for name, axis, sign in (("+x", 0, 1), ("-x", 0, -1), ("+y", 1, 1), ("-y", 1, -1)):
        across = 1 - axis
        along = sign * (centres[:, axis] - supply.centre[axis])
        band = under & (np.abs(centres[:, across] - (cy, cx)[axis]) <= supply.size[0])
        band &= along > 0
        positions = np.unique(np.round(along[band], 4))
        fastest = np.array(
            [
                speed[band][np.isclose(along[band], p, atol=1e-4)].max()
                for p in positions
            ]
        )
        directions[name] = throws_from_speeds(
            positions, fastest, velocities, start_m=supply.size[0] / 2
        )
    mean = {}
    for velocity in velocities:
        values = [d[velocity] for d in directions.values() if d[velocity] is not None]
        mean[velocity] = float(np.mean(values)) if values else None
    return {"directions": directions, "mean": mean}


def compare(run_dir: Path, neck_mm: int | None) -> dict:
    """Return the simulated and catalogue throws for a finished throw run."""
    request = read_request(run_dir)
    supply = request.room.supplies[0]
    flow_l_s = supply.flow_m3_h / 3.6
    catalogue = catalogue_throw_m(supply.model or "", flow_l_s, neck_mm)
    simulated = simulated_throws(run_dir)
    rows = []
    for velocity, expected in catalogue.items():
        got = simulated["mean"][velocity]
        rows.append(
            {
                "terminal_m_s": velocity,
                "catalogue_m": round(expected, 2),
                "simulated_m": None if got is None else round(got, 2),
                "error_pct": None
                if got is None
                else round(100 * (got - expected) / expected, 1),
            }
        )
    return {
        "model": supply.model,
        "flow_l_s": round(flow_l_s, 1),
        "neck_mm": neck_mm,
        "mesh": request.mesh,
        "effective_area_m2": round(supply.effective_area(request.room.height_m)[0], 4),
        "effective_area_typical": supply.effective_area_m2 is None,
        "rows": rows,
        "directions": {
            name: {str(v): None if t is None else round(t, 2) for v, t in d.items()}
            for name, d in simulated["directions"].items()
        },
    }


def main() -> None:
    """Run a throw test and write its comparison to validation/results."""
    from simulation.case.run_simulation import run_simulation
    from simulation.runs import create_run, read_status, run_folder

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("model")
    parser.add_argument("flow_l_s", type=float)
    parser.add_argument("--neck", type=int, default=None)
    parser.add_argument("--mesh", default="coarse")
    parser.add_argument(
        "--effective-area", type=float, help="A_k to try instead of the library's"
    )
    parser.add_argument("--run", help="Compare an existing run instead")
    args = parser.parse_args()
    if args.run:
        folder = Path(args.run)
    else:
        room = throw_room(args.model, args.flow_l_s, args.neck, args.effective_area)
        request = RunRequest(
            room=room, scenario=room.default_scenario(), mesh=args.mesh
        )
        status = create_run(request, state="running")
        folder = run_folder(status.id)
        run_simulation(folder, cores=int(os.environ.get("CORES", "4")))
        if read_status(folder).state != "succeeded":
            raise SystemExit(read_status(folder).error)
    result = compare(folder, args.neck)
    result["run"] = folder.name
    area = f"-ak{args.effective_area:g}" if args.effective_area else ""
    out = RESULTS_DIR / f"throw-{args.model}-{args.flow_l_s:g}-{args.mesh}{area}.json"
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
