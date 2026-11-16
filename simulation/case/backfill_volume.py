"""Give an old run a final 3D volume, from its kept `case/` folder.

Usage: `python -m simulation.case.backfill_volume RUN_ID`.

Runs made before the 3D replay have no volume files. If the run's `case/` folder
is still there, this writes `volume.bin.gz` from its last fields, so its
**Comfort** step gains the 3D layers. The **Solve** snapshots can't be
backfilled: nothing was recorded between. The grid is rebuilt from the run's
mesh preview (uniform for runs before format 4), so it matches the case.
"""

import argparse
import gzip
import json
from pathlib import Path

from simulation.case.mesh_grid import MeshGrid
from simulation.case.read_fields import latest_time_dir, read_internal_field
from simulation.case.select_cells import select_cells
from simulation.case.snapshots import FINAL_VOLUME_FILE
from simulation.case.summarise_results import SolvedFields, write_final_volume
from simulation.case.write_case import KELVIN, CasePlan, plan_case
from simulation.energy_balance import zone_energy_balance
from simulation.loads import resolve_loads
from simulation.runs import read_request, run_folder


def run_grid(run_dir: Path) -> MeshGrid:
    """Return the grid a run was meshed on, from its mesh preview."""
    with gzip.open(run_dir / "mesh.json.gz", "rt") as file:
        grid = json.load(file)["grid"]
    if "x" in grid:
        return MeshGrid(tuple(grid["x"]), tuple(grid["y"]), tuple(grid["z"]))
    return MeshGrid.uniform(
        tuple(grid["origin"]), tuple(grid["counts"]), tuple(grid["spacing"])
    )


def backfill(run_dir: Path) -> Path:
    """Write the run's final volume and return its path.

    Raises:
        FileNotFoundError: The run has no `case/` fields to read.
    """
    request = read_request(run_dir)
    grid = run_grid(run_dir)
    loads = resolve_loads(request.room, request.scenario)
    zone = zone_energy_balance(loads)
    wall_watts = [
        w.conductance_w_k * (loads.outdoor_c - zone.room_c) + w.solar_w
        for w in loads.walls
    ]
    selection = select_cells(request.room, loads, grid, wall_watts)
    template = plan_case(run_dir / "case", request.room, request.scenario, request.mesh)
    plan = CasePlan(
        case_dir=run_dir / "case",
        room=request.room,
        scenario=request.scenario,
        preset=request.mesh,
        grid=grid,
        loads=loads,
        zone=zone,
        selection=selection,
        max_iterations=template.max_iterations,
    )
    time_dir = latest_time_dir(plan.case_dir)
    cells = len(selection.fluid)
    suffix = "Mean" if (time_dir / "TMean").exists() else ""
    fields = SolvedFields(
        air_c=read_internal_field(time_dir / f"T{suffix}", cells) - KELVIN,
        velocity=read_internal_field(time_dir / f"U{suffix}", cells),
    )
    path = run_dir / FINAL_VOLUME_FILE
    write_final_volume(plan, fields, path)
    return path


def main() -> None:
    """Backfill the run named on the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    args = parser.parse_args()
    path = backfill(run_folder(args.run_id))
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
