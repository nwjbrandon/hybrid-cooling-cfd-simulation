"""Grid convergence index (GCI) for a room: run three grids and report the uncertainty.

Usage: `python -m simulation.case.grid_study ROOM [--cores N]`, where ROOM is a
library room id or a room file. It runs the room on the coarse, medium and fine
presets (each an ordinary run, with its own replay), then follows Celik et al.
(2008) [Celik08] for quantities fixed in advance:

1. representative cell size h = (V / N)^(1/3) per grid (a graded grid isn't
   refined uniformly); refinement ratios r = h_coarse / h_fine;
2. observed order p by fixed-point iteration (the non-constant r form);
3. extrapolated value, approximate and extrapolated relative errors, and
   GCI_fine = 1.25 e_a / (r21^p - 1).

Temperatures enter as the rise above the supply temperature, so relative
errors mean something. Each grid must have converged first; watts are scaled to
each source on every grid, so the load is the same.
"""

import argparse
import json
import math
import os
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from simulation.case.read_fields import latest_time_dir, read_internal_field
from simulation.case.run_simulation import run_simulation
from simulation.case.write_case import KELVIN, plan_case
from simulation.constants import OCCUPIED_ZONE_M
from simulation.room import Room
from simulation.room_source import ROOM_SUFFIXES
from simulation.rooms import find_room, load_room
from simulation.runs import (
    RunRequest,
    create_run,
    read_request,
    read_status,
    run_folder,
)

PRESETS = ("fine", "medium", "coarse")
SAFETY_FACTOR = 1.25
LINE_STEP_M = 0.1


@dataclass(frozen=True)
class Gci:
    """Celik et al.'s quantities for one variable on three grids (1 = finest)."""

    phi: tuple[float, float, float]
    r21: float
    r32: float
    order: float
    extrapolated: float
    error_approx: float
    error_extrapolated: float
    gci_fine: float
    oscillatory: bool
    converged_order: bool


def gci(phi1: float, phi2: float, phi3: float, r21: float, r32: float) -> Gci:
    """Return the GCI of a quantity on fine (1), medium (2) and coarse (3) grids."""
    e32, e21 = phi3 - phi2, phi2 - phi1
    if e21 == 0 or e32 == 0:
        return Gci(
            (phi1, phi2, phi3), r21, r32, math.nan, phi1, 0.0, 0.0, 0.0, False, False
        )
    ratio = e32 / e21
    sign = 1.0 if ratio > 0 else -1.0
    order = 1.0 / math.log(r21) * abs(math.log(abs(ratio)))
    converged = False
    for _ in range(200):
        q = math.log((r21**order - sign) / (r32**order - sign))
        updated = abs(math.log(abs(ratio)) + q) / math.log(r21)
        if abs(updated - order) < 1e-10:
            order, converged = updated, True
            break
        order = updated
    factor = r21**order
    extrapolated = (factor * phi1 - phi2) / (factor - 1)
    error_approx = abs((phi1 - phi2) / phi1) if phi1 else math.inf
    error_extrapolated = (
        abs((extrapolated - phi1) / extrapolated) if extrapolated else math.inf
    )
    return Gci(
        phi=(phi1, phi2, phi3),
        r21=r21,
        r32=r32,
        order=order,
        extrapolated=extrapolated,
        error_approx=error_approx,
        error_extrapolated=error_extrapolated,
        gci_fine=SAFETY_FACTOR * error_approx / (factor - 1),
        oscillatory=sign < 0,
        converged_order=converged,
    )


def representative_size(volume_m3: float, cells: int) -> float:
    """Return h = (V / N)^(1/3)."""
    return (volume_m3 / cells) ** (1 / 3)


def quantities(run_dir: Path) -> dict[str, float | list[float]]:
    """Return the fixed quantities from a finished run's fields.

    Mean occupied temperature rise above the supply and mean occupied speed
    (volume-weighted), and temperature rise and speed along two vertical lines
    (room centre, and a quarter of the way across), sampled every 0.1 m.
    """
    request = read_request(run_dir)
    plan = plan_case(run_dir / "case", request.room, request.scenario, request.mesh)
    time_dir = latest_time_dir(plan.case_dir)
    cells = len(plan.selection.fluid)
    suffix = "Mean" if (time_dir / "TMean").exists() else ""
    temperature = read_internal_field(time_dir / f"T{suffix}", cells) - KELVIN
    velocity = read_internal_field(time_dir / f"U{suffix}", cells)
    speed = np.linalg.norm(velocity, axis=1)
    supply_c = plan.loads.supplies[0].temperature_c
    centres = plan.grid.centres()[plan.selection.fluid]
    volumes = plan.grid.volumes()[plan.selection.fluid]
    occupied = (centres[:, 2] >= OCCUPIED_ZONE_M[0]) & (
        centres[:, 2] <= OCCUPIED_ZONE_M[1]
    )
    weights = volumes[occupied]
    result: dict[str, float | list[float]] = {
        "occupied_rise_k": float(
            np.average(temperature[occupied] - supply_c, weights=weights)
        ),
        "occupied_speed_m_s": float(np.average(speed[occupied], weights=weights)),
    }
    xs = [p[0] for p in request.room.footprint]
    ys = [p[1] for p in request.room.footprint]
    heights = np.arange(
        LINE_STEP_M, request.room.height_m - LINE_STEP_M / 2, LINE_STEP_M
    )
    for name, (fx, fy) in {"centre": (0.5, 0.5), "quarter": (0.25, 0.25)}.items():
        x = min(xs) + fx * (max(xs) - min(xs))
        y = min(ys) + fy * (max(ys) - min(ys))
        points = np.column_stack(
            [np.full(len(heights), x), np.full(len(heights), y), heights]
        )
        nearest = _nearest(centres, points)
        result[f"line_{name}_rise_k"] = (
            (temperature[nearest] - supply_c).round(4).tolist()
        )
        result[f"line_{name}_speed_m_s"] = speed[nearest].round(4).tolist()
    return result


def _nearest(centres: np.ndarray, points: np.ndarray) -> np.ndarray:
    return np.array([int(np.argmin(((centres - p) ** 2).sum(axis=1))) for p in points])


def study(room: Room, run_dirs: dict[str, Path]) -> dict:
    """Return the GCI report from runs of the three presets."""
    sizes = {}
    values = {}
    for preset, folder in run_dirs.items():
        summary = json.loads((folder / "summary.json").read_text())
        volume = room.floor_area_m2() * room.height_m
        sizes[preset] = representative_size(volume, summary["cells"])
        values[preset] = quantities(folder)
    r21 = sizes["medium"] / sizes["fine"]
    r32 = sizes["coarse"] / sizes["medium"]
    report: dict = {
        "room": room.id,
        "runs": {preset: folder.name for preset, folder in run_dirs.items()},
        "h_m": sizes,
        "r21": r21,
        "r32": r32,
        "ratios_ok": r21 > 1.3 and r32 > 1.3,
        "scalars": {},
        "lines": {},
    }
    for key in ("occupied_rise_k", "occupied_speed_m_s"):
        result = gci(
            values["fine"][key], values["medium"][key], values["coarse"][key], r21, r32
        )
        report["scalars"][key] = asdict(result)
    for key in values["fine"]:
        if not key.startswith("line_"):
            continue
        results = [
            gci(f, m, c, r21, r32)
            for f, m, c in zip(
                values["fine"][key],
                values["medium"][key],
                values["coarse"][key],
                strict=True,
            )
        ]
        finite = [g for g in results if math.isfinite(g.order)]
        report["lines"][key] = {
            "gci_fine_mean": float(np.mean([g.gci_fine for g in finite]))
            if finite
            else None,
            "order_mean": float(np.mean([g.order for g in finite])) if finite else None,
            "oscillatory_share": (
                sum(g.oscillatory for g in finite) / len(finite) if finite else None
            ),
        }
    return report


def main() -> None:
    """Run the three grids and print the GCI report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("room", help="Room id or path to a room file")
    parser.add_argument("--cores", type=int, default=os.cpu_count() or 1)
    parser.add_argument(
        "--runs",
        nargs=3,
        metavar=("FINE", "MEDIUM", "COARSE"),
        help="Reuse finished runs",
    )
    args = parser.parse_args()
    path = Path(args.room)
    room = load_room(path) if path.suffix in ROOM_SUFFIXES else find_room(args.room)
    run_dirs: dict[str, Path] = {}
    for index, preset in enumerate(PRESETS):
        if args.runs:
            run_dirs[preset] = run_folder(args.runs[index])
            continue
        request = RunRequest(room=room, scenario=room.default_scenario(), mesh=preset)
        status = create_run(request, state="running")
        folder = run_folder(status.id)
        print(f"Run {status.id}: {room.name}, {preset} mesh")
        run_simulation(folder, args.cores)
        final = read_status(folder)
        if final.state != "succeeded":
            raise SystemExit(f"{preset} run failed:\n{final.error}")
        run_dirs[preset] = folder
    report = study(room, run_dirs)
    out = run_dirs["fine"].parent / f"gci-{room.id}-{run_dirs['fine'].name}.json"
    out.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
