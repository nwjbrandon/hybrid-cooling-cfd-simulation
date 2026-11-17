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
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from simulation.case.air_quality import SCALARS
from simulation.case.foam_format import write_atomically
from simulation.case.mesh_preview import write_mesh_preview
from simulation.case.read_fields import (
    latest_time_dir,
    read_internal_field,
    read_monitors,
    read_outlet_history,
    read_patch_values,
    read_surface_history,
)
from simulation.case.snapshots import (
    FINAL_VOLUME_FILE,
    ProbeReader,
    SnapshotWriter,
    VolumeWriter,
    write_history,
)
from simulation.case.steady_state import (
    Convergence,
    assess,
    envelope_gain_history,
    exhaust_c,
    heat_added_w,
    opening_flows,
)
from simulation.case.summarise_results import (
    SolvedFields,
    summarise,
    write_final_volume,
)
from simulation.case.write_case import (
    AVERAGE_ITERATIONS,
    HEAT_RAMP_ITERATIONS,
    KELVIN,
    SECOND_ORDER_AFTER_ITERATIONS,
    SOLVER,
    WALL_PATCHES,
    CasePlan,
    plan_case,
    write_cell_sets,
    write_control,
    write_fields,
    write_points,
    write_schemes,
    write_solution,
    write_system,
)
from simulation.checks import run_checks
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
        plan = plan_case(
            case_dir, request.room, request.scenario, request.mesh, request.turbulence
        )
        cores = cores_for(len(plan.selection.fluid), cores)
        write_system(plan, cores)
        write_mesh_preview(plan, run_dir)
        begin_stage(run_dir, "Meshing", progress=0.01)
        patch_faces = _mesh(plan)
        write_mesh_preview(plan, run_dir, patch_faces)
        write_fields(plan, patch_faces)
        begin_stage(run_dir, "Solving", progress=0.02)
        outcome = _solve(plan, cores, run_dir)
        begin_stage(run_dir, "Scoring comfort", progress=0.97)
        _write_results(plan, run_dir, outcome, cores, time.monotonic() - started)
        finish_stages(
            run_dir, state="succeeded", stage="Done", progress=1.0, error=None
        )
    except Exception as error:
        finish_stages(run_dir, state="failed", stage="Failed", error=str(error))


def _mesh(plan: CasePlan) -> dict[str, int]:
    case = plan.case_dir
    _tool(case, "blockMesh")
    write_points(plan)
    write_cell_sets(plan)
    _tool(case, "setsToZones", "-noFlipMap")
    _tool(case, "subsetMesh", "fluid", "-patch", "walls", "-overwrite")
    _tool(case, "topoSet")
    _tool(case, "createPatch", "-overwrite")
    if plan.baffles():
        _tool(case, "createBaffles", "-overwrite")
    sizes = patch_sizes(case / "constant/polyMesh/boundary")
    for patch, shape in zip(plan.opening_patches(), plan.openings, strict=True):
        if not sizes.get(patch):
            raise ValueError(f"{shape.opening.name} has no faces on this grid")
    for patch, supply in zip(plan.supply_patches(), plan.room.supplies, strict=True):
        if not sizes.get(patch):
            raise ValueError(f"{supply.name} doesn't touch a wall, floor or ceiling")
    for patch, grille in zip(plan.return_patches(), plan.room.returns, strict=True):
        if not sizes.get(patch):
            raise ValueError(f"{grille.name} doesn't touch a wall, floor or ceiling")
    return sizes


@dataclass
class SolveOutcome:
    """How the solve ended: why, its last convergence check, and averaging."""

    reason: str = "max_iterations"
    convergence: Convergence | None = None
    average_from: int | None = None


def _solve(plan: CasePlan, cores: int, run_dir: Path) -> SolveOutcome:
    case = plan.case_dir
    if cores > 1:
        _tool(case, "decomposePar", "-force")
        command = ["mpirun", "-np", str(cores), SOLVER, "-case", str(case), "-parallel"]
    else:
        command = [SOLVER, "-case", str(case)]
    log_path = case / "log.solver"
    log_path.write_text("")
    fixed = plan.selection.fixed_heat_w()
    envelope = plan.selection.envelope
    outcome = SolveOutcome()
    end_time = plan.max_iterations
    probes = ProbeReader(case)
    snapshots = SnapshotWriter(plan, run_dir)
    volume_probes = ProbeReader(case, "volume")
    volumes = VolumeWriter(plan, run_dir)
    # The solver stops exactly where the relaxation and the turbulence schemes
    # change, and restarts with the new files: switching them when a poll noticed
    # the iteration made the same request give different results, since buoyant
    # plumes amplify a few iterations' difference.
    stages = [HEAT_RAMP_ITERATIONS, SECOND_ORDER_AFTER_ITERATIONS, None]
    for stage, stop in enumerate(stages):
        if stage == 1:
            write_solution(plan, after_ramp=True)
        elif stage == 2:
            write_schemes(plan, second_order_turbulence=True)
        write_control(plan, average_from=None, end_time=stop or end_time)
        with log_path.open("a") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            while process.poll() is None:
                time.sleep(POLL_SECONDS)
                for row in probes.read():
                    snapshots.write(*row)
                for row in volume_probes.read():
                    volumes.write(*row)
                iteration = last_iteration(log_path)
                update_status(
                    run_dir,
                    iteration=iteration,
                    progress=round(0.02 + 0.95 * min(1, iteration / end_time), 3),
                )
                history = read_outlet_history(case)
                monitors = read_monitors(case)
                gains = envelope_gain_history(case, envelope)
                write_history(
                    plan, run_dir, history, monitors, outcome.average_from, gains
                )
                if stop is not None or outcome.reason != "max_iterations":
                    continue
                if outcome.average_from is not None:
                    if iteration >= outcome.average_from + AVERAGE_ITERATIONS:
                        outcome.reason = "averaged"
                        _request_stop(case)
                    continue
                check = assess(
                    history,
                    monitors,
                    read_surface_history(case, "supplyFlow"),
                    read_surface_history(case, "returnFlow"),
                    plan.loads.supplies,
                    heat_added_w(fixed, gains),
                    opening_w=_opening_heat_w(plan, history),
                )
                outcome.convergence = check
                if check.decision == "settled":
                    outcome.reason = "settled"
                    _request_stop(case)
                elif check.decision == "average":
                    outcome.average_from = iteration
                    end_time = max(end_time, iteration + AVERAGE_ITERATIONS + 10)
                    write_control(plan, average_from=iteration, end_time=end_time)
        if process.returncode != 0:
            break
    for row in probes.read():
        snapshots.write(*row)
    for row in volume_probes.read():
        volumes.write(*row)
    monitors = read_monitors(case)
    write_history(
        plan,
        run_dir,
        read_outlet_history(case),
        monitors,
        outcome.average_from,
        envelope_gain_history(case, envelope),
    )
    if process.returncode != 0:
        raise ToolError(f"{SOLVER} failed:\n{_tail(log_path)}")
    if cores > 1:
        _tool(case, "reconstructPar", "-latestTime")
    return outcome


def _write_results(
    plan: CasePlan, run_dir: Path, outcome: SolveOutcome, cores: int, seconds: float
) -> None:
    case = plan.case_dir
    time_dir = latest_time_dir(case)
    cells = len(plan.selection.fluid)
    averaged = outcome.reason == "averaged" and (time_dir / "TMean").exists()
    suffix = "Mean" if averaged else ""
    fields = SolvedFields(
        air_c=read_internal_field(time_dir / f"T{suffix}", cells) - KELVIN,
        velocity=read_internal_field(time_dir / f"U{suffix}", cells),
        k=read_internal_field(time_dir / "k", cells)
        if (time_dir / "k").exists()
        else None,
        scalars={
            name: read_internal_field(time_dir / name, cells)
            for name in SCALARS
            if (time_dir / name).exists()
        },
    )
    history = read_outlet_history(case)
    window = AVERAGE_ITERATIONS if averaged else 200
    # The exhaust's CO2 over the same window as its temperature, not the last value.
    fields = replace(
        fields,
        exhaust_co2_ppm=_recent_mean(read_surface_history(case, "outletAir"), window),
    )
    exhaust = exhaust_c(history, window)
    fields = replace(
        fields, openings=opening_flows(case, plan.openings, exhaust, window) or None
    )
    slices, summary = summarise(plan, fields, exhaust)
    write_final_volume(plan, fields, run_dir / FINAL_VOLUME_FILE)
    final = assess(
        history,
        read_monitors(case),
        read_surface_history(case, "supplyFlow"),
        read_surface_history(case, "returnFlow"),
        plan.loads.supplies,
        summary["energy"]["added_w"],
        energy_window=window,
        opening_w=sum(o["heat_w"] for o in fields.openings or []),
    )
    swing = outcome.convergence or final
    summary |= {
        "mesh": plan.preset,
        "iterations": int(float(time_dir.name)),
        "settled": outcome.reason in ("settled", "averaged"),
        "cores": cores,
        "runtime_s": round(seconds),
        "turbulence": plan.turbulence,
        "convergence": {
            **final.as_dict(),
            "stopped": outcome.reason,
            "averaged": averaged,
            "average_from": outcome.average_from,
            "oscillation_k": round(swing.oscillation_k, 3),
            "oscillation_pct": round(swing.oscillation_pct, 1),
            "unsteady": swing.unsteady,
        },
        "yplus": _yplus(time_dir),
    }
    summary["checks"] = [c.as_dict() for c in run_checks(summary)]
    with gzip.open(run_dir / "slices.json.gz", "wt") as file:
        json.dump(slices, file, separators=(",", ":"))
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2))


def _opening_heat_w(plan: CasePlan, history: np.ndarray) -> float:
    """Return the heat carried out through openings lately (0 without any)."""
    if not plan.openings or not len(history):
        return 0.0
    flows = opening_flows(plan.case_dir, plan.openings, exhaust_c(history))
    return sum(o["heat_w"] for o in flows)


def _recent_mean(rows: np.ndarray, window: int) -> float | None:
    """Return the mean of the last `window` iterations' values (None if none)."""
    if not len(rows):
        return None
    return float(rows[rows[:, 0] > rows[-1, 0] - window, 1].mean())


def _yplus(time_dir: Path) -> dict | None:
    """Return y+ on the walls at the end: 5th, 50th and 95th percentile."""
    path = time_dir / "yPlus"
    if not path.exists():
        return None
    values = read_patch_values(path, WALL_PATCHES)
    values = values[values > 0]
    if not len(values):
        return None
    p5, p50, p95 = np.percentile(values, [5, 50, 95])
    return {
        "p5": round(float(p5), 1),
        "p50": round(float(p50), 1),
        "p95": round(float(p95), 1),
    }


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
    write_atomically(control, text)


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
