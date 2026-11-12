"""Run one CFD simulation in a run folder: mesh, solve, post-process.

Run it as `python -m simulation.case.run_simulation RUN_DIR --cores N`. It runs
as its own process group, so stopping it also stops the MPI ranks it starts.
"""

import argparse
import gzip
import json
import os
import re
import subprocess
import time
from pathlib import Path

from simulation.case.mesh_preview import write_mesh_preview
from simulation.case.read_fields import (
    latest_time_dir,
    read_internal_field,
    read_outlet_history,
)
from simulation.case.snapshots import ProbeReader, SnapshotWriter, write_history
from simulation.case.steady_state import exhaust_c, is_settled
from simulation.case.summarise_results import SolvedFields, summarise
from simulation.case.write_case import (
    KELVIN,
    OUTLET_PATCH,
    SOLVER,
    CasePlan,
    plan_case,
    write_cell_sets,
    write_fields,
    write_system,
)
from simulation.runs import begin_stage, finish_stages, read_request, update_status

POLL_SECONDS = 2.0
# Below about this many cells per MPI rank, ranks spend more time talking than
# solving: a 4,400-cell room ran faster on 2 cores than on 8.
CELLS_PER_CORE = 2000
LOG_TAIL_BYTES = 2048
_ITERATION = re.compile(r"^Time = (\d+)", re.MULTILINE)


class ToolError(RuntimeError):
    """An OpenFOAM tool failed; the message ends with its log's last lines."""


def run_simulation(run_dir: Path, cores: int) -> None:
    """Run the request in `run_dir` and record progress in its status.

    Any failure is recorded as the run's error rather than raised.
    """
    started = time.monotonic()
    case_dir = run_dir / "case"
    try:
        request = read_request(run_dir)
        begin_stage(run_dir, "Planning", state="running", progress=0)
        plan = plan_case(case_dir, request.room, request.scenario, request.mesh)
        cores = cores_for(len(plan.selection.fluid), cores)
        write_system(plan, cores)
        write_mesh_preview(plan, run_dir)
        begin_stage(run_dir, "Meshing", progress=0.01)
        patch_faces = _mesh(plan)
        write_mesh_preview(plan, run_dir, patch_faces)
        write_fields(plan, patch_faces)
        begin_stage(run_dir, "Solving", progress=0.02)
        reason = _solve(plan, cores, run_dir)
        begin_stage(run_dir, "Scoring comfort", progress=0.97)
        _write_results(plan, run_dir, reason, cores, time.monotonic() - started)
        finish_stages(
            run_dir, state="succeeded", stage="Done", progress=1.0, error=None
        )
    except Exception as error:
        finish_stages(run_dir, state="failed", stage="Failed", error=str(error))


def _mesh(plan: CasePlan) -> dict[str, int]:
    case = plan.case_dir
    _tool(case, "blockMesh")
    write_cell_sets(plan)
    _tool(case, "setsToZones", "-noFlipMap")
    _tool(case, "subsetMesh", "fluid", "-patch", "walls", "-overwrite")
    _tool(case, "topoSet")
    _tool(case, "createPatch", "-overwrite")
    sizes = patch_sizes(case / "constant/polyMesh/boundary")
    for patch, supply in zip(plan.supply_patches(), plan.room.supplies, strict=True):
        if not sizes.get(patch):
            raise ValueError(f"{supply.name} doesn't touch a wall, floor or ceiling")
    if not sizes.get(OUTLET_PATCH):
        raise ValueError("No return grille touches a wall, floor or ceiling")
    return sizes


def _solve(plan: CasePlan, cores: int, run_dir: Path) -> str:
    case = plan.case_dir
    if cores > 1:
        _tool(case, "decomposePar", "-force")
        command = ["mpirun", "-np", str(cores), SOLVER, "-case", str(case), "-parallel"]
    else:
        command = [SOLVER, "-case", str(case)]
    log_path = case / "log.solver"
    added = sum(zone.watts for zone in plan.selection.heat)
    reason = "max_iterations"
    probes = ProbeReader(case)
    snapshots = SnapshotWriter(plan, run_dir)
    with log_path.open("w") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        while process.poll() is None:
            time.sleep(POLL_SECONDS)
            for row in probes.read():
                snapshots.write(*row)
            iteration = last_iteration(log_path)
            update_status(
                run_dir,
                iteration=iteration,
                progress=round(0.02 + 0.95 * iteration / plan.max_iterations, 3),
            )
            history = read_outlet_history(case)
            write_history(plan, run_dir, history)
            if reason != "settled" and is_settled(history, plan.loads.supplies, added):
                reason = "settled"
                _request_stop(case)
    for row in probes.read():
        snapshots.write(*row)
    write_history(plan, run_dir, read_outlet_history(case))
    if process.returncode != 0:
        raise ToolError(f"{SOLVER} failed:\n{_tail(log_path)}")
    if cores > 1:
        _tool(case, "reconstructPar", "-latestTime")
    return reason


def _write_results(
    plan: CasePlan, run_dir: Path, reason: str, cores: int, seconds: float
) -> None:
    time_dir = latest_time_dir(plan.case_dir)
    cells = len(plan.selection.fluid)
    fields = SolvedFields(
        air_c=read_internal_field(time_dir / "T", cells) - KELVIN,
        velocity=read_internal_field(time_dir / "U", cells),
    )
    exhaust = exhaust_c(read_outlet_history(plan.case_dir))
    slices, summary = summarise(plan, fields, exhaust)
    summary |= {
        "mesh": plan.preset,
        "iterations": int(float(time_dir.name)),
        "settled": reason == "settled",
        "cores": cores,
        "runtime_s": round(seconds),
    }
    with gzip.open(run_dir / "slices.json.gz", "wt") as file:
        json.dump(slices, file, separators=(",", ":"))
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2))


def cores_for(cells: int, available: int) -> int:
    """Return how many MPI ranks to use: one per `CELLS_PER_CORE` cells at most."""
    return max(1, min(available, cells // CELLS_PER_CORE))


def patch_sizes(boundary: Path) -> dict[str, int]:
    """Return each patch's face count from a `polyMesh/boundary` file."""
    text = boundary.read_text()
    found = re.findall(r"(\w+)\s*\{[^}]*?nFaces\s+(\d+);", text)
    return {name: int(count) for name, count in found}


def last_iteration(log_path: Path) -> int:
    """Return the last iteration a solver log reports, or 0."""
    with log_path.open("rb") as log:
        log.seek(0, os.SEEK_END)
        log.seek(max(0, log.tell() - LOG_TAIL_BYTES * 4))
        found = _ITERATION.findall(log.read().decode(errors="replace"))
    return int(found[-1]) if found else 0


def _request_stop(case: Path) -> None:
    control = case / "system/controlDict"
    text = control.read_text().replace("stopAt endTime;", "stopAt writeNow;")
    control.write_text(text)


def _tool(case: Path, name: str, *args: str) -> None:
    log_path = case / f"log.{name}"
    with log_path.open("w") as log:
        result = subprocess.run(
            [name, "-case", str(case), *args],
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
        )
    if result.returncode != 0:
        raise ToolError(f"{name} failed:\n{_tail(log_path)}")


def _tail(log_path: Path) -> str:
    text = log_path.read_text(errors="replace")
    return text[-LOG_TAIL_BYTES:]


def main() -> None:
    """Run the simulation in the folder given on the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--cores", type=int, default=os.cpu_count() or 1)
    args = parser.parse_args()
    run_simulation(args.run_dir.resolve(), args.cores)


if __name__ == "__main__":
    main()
