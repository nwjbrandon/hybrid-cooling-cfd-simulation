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
from simulation.case.mesh_grid import FACILITY_CELL_BUDGET
from simulation.case.mesh_preview import write_mesh_preview
from simulation.case.read_fields import (
    latest_time_dir,
    read_internal_field,
    read_monitors,
    read_outlet_history,
    read_patch_values,
    read_surface_history,
)
from simulation.case.resources import (
    CORE_SECONDS_PER_CELL_ITERATION,
    MemoryMonitor,
    check_budget,
    check_memory,
    killed_for_memory,
    out_of_memory_message,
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
from simulation.case.warm_start import (
    WARM_START_ITERATION,
    WarmStartError,
    mesh_signature,
    seed_fields,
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
from simulation.runs import (
    begin_stage,
    finish_stages,
    read_request,
    read_status,
    record_peaks,
    stage_seconds,
    update_status,
)

POLL_SECONDS = 2.0
# Below about this many cells per MPI rank, ranks spend more time talking than
# solving: the 43,000-cell office took 0.051 s an iteration on 4 ranks and
# 0.069 s on 8 (PR 12, how-it-works.md).
CELLS_PER_CORE = 10_000
LOG_TAIL_BYTES = 2048
_ITERATION = re.compile(r"^Time = (\d+)", re.MULTILINE)


class ToolError(RuntimeError):
    """An OpenFOAM tool failed; the message ends with its log's last lines."""

    def __init__(self, message: str, killed: bool = False) -> None:
        """Record whether the kernel killed it (as it does for memory)."""
        super().__init__(message)
        self.killed = killed


def run_simulation(run_dir: Path, cores: int, resume: bool = False) -> None:
    """Run the request in `run_dir` and record progress in its status.

    With `resume`, a case already meshed and partly solved (a cluster job
    requeued after a node failed) carries on from its latest restart files
    instead of starting again. Any failure is recorded as the run's error
    rather than raised.
    """
    started = time.monotonic()
    case_dir = run_dir / "case"
    monitor = MemoryMonitor()

    def stage(name: str, **changes: object) -> None:
        monitor.stage(name)
        begin_stage(run_dir, name, **changes)

    try:
        request = read_request(run_dir)
        stage("Planning", state="running", progress=0)
        plan = plan_case(
            case_dir, request.room, request.scenario, request.mesh, request.turbulence
        )
        cores = cores_for(len(plan.selection.fluid), cores)
        # Refuse a run that won't fit, with the numbers, before meshing it.
        if plan.preset == "facility":
            check_budget(len(plan.selection.fluid), cell_budget(), cores)
        check_memory(len(plan.selection.fluid), cores)
        resumed = latest_restart(case_dir) if resume else 0
        if resumed:
            patch_faces = patch_sizes(case_dir / "constant/polyMesh/boundary")
            warm: dict = {}
        else:
            write_system(plan, cores)
            write_mesh_preview(plan, run_dir)
            stage("Meshing", progress=0.01)
            patch_faces = _mesh(plan)
            write_mesh_preview(plan, run_dir, patch_faces)
            write_fields(plan, patch_faces)
        signature = mesh_signature(
            [plan.grid.lines(a) for a in range(3)], plan.selection.fluid, patch_faces
        )
        if not resumed:
            warm = _warm_start(plan, run_dir, request.warm_start_from, signature)
        stage("Solving", progress=0.02)
        outcome = _solve(
            plan,
            cores,
            run_dir,
            warm=warm.get("used", False),
            resume_from=resumed,
            write_every=restart_every(len(plan.selection.fluid), cores),
        )
        stage("Scoring comfort", progress=0.97)
        _write_results(
            plan, run_dir, outcome, cores, time.monotonic() - started, monitor
        )
        _add_to_summary(
            run_dir,
            mesh_signature=signature,
            warm_start=warm or None,
            resumed_from=resumed or None,
            solver=solver_identity(),
        )
        finish_stages(
            run_dir, state="succeeded", stage="Done", progress=1.0, error=None
        )
    except Exception as error:
        message = str(error)
        if isinstance(error, ToolError) and error.killed:
            message = out_of_memory_message(
                monitor.current or "running", monitor.peak_mb()
            )
        finish_stages(run_dir, state="failed", stage="Failed", error=message)
    finally:
        record_peaks(run_dir, monitor.stop())


def _mesh(plan: CasePlan) -> dict[str, int]:
    case = plan.case_dir
    _tool(case, "blockMesh")
    write_points(plan)
    write_cell_sets(plan)
    _tool(case, "setsToZones", "-noFlipMap")
    _tool(case, "subsetMesh", "fluid", "-patch", "walls", "-overwrite")
    _tool(case, "topoSet")
    _tool(case, "createPatch", "-overwrite")
    if plan.baffles() or plan.room.partitions:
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


def _warm_start(
    plan: CasePlan, run_dir: Path, source_id: str | None, signature: str
) -> dict:
    """Seed the case from another run's result if asked and the meshes match."""
    if not source_id:
        return {}
    source = run_dir.parent / source_id
    summary_path = source / "summary.json"
    result: dict = {"from": source_id, "used": False}
    if not summary_path.exists():
        return result | {"reason": "the source run has no result"}
    theirs = json.loads(summary_path.read_text()).get("mesh_signature")
    if theirs != signature:
        return result | {"reason": "the source run's mesh is different"}
    try:
        copied = seed_fields(plan.case_dir, source / "case")
    except WarmStartError as error:
        return result | {"reason": str(error)}
    return result | {"used": True, "fields": copied, "start": WARM_START_ITERATION}


def _add_to_summary(run_dir: Path, **entries: object) -> None:
    path = run_dir / "summary.json"
    summary = json.loads(path.read_text())
    summary |= {k: v for k, v in entries.items() if v is not None}
    path.write_text(json.dumps(summary, indent=2))


def cell_budget() -> int:
    """Return the facility mesh's cell budget (a cluster job raises it).

    The laptop's 3 M cells unless `SIMULATION_CELL_BUDGET` is set.
    """
    configured = os.environ.get("SIMULATION_CELL_BUDGET", "")
    return int(configured) if configured else FACILITY_CELL_BUDGET


def solver_identity() -> dict:
    """Return the solver image and OpenFOAM version a run used (C48).

    Cluster images are tagged per release (`SOLVER_IMAGE`, set when the image is
    built), so an old run can be re-run on the image that made it.
    """
    return {
        "image": os.environ.get("SOLVER_IMAGE", "local build"),
        "openfoam": os.environ.get("WM_PROJECT_VERSION", "v2512"),
    }


def latest_restart(case_dir: Path) -> int:
    """Return the latest iteration a case has fields for (0 when none)."""
    times = [
        int(p.name)
        for folder in (case_dir, case_dir / "processor0")
        if folder.is_dir()
        for p in folder.iterdir()
        if p.is_dir() and p.name.isdigit()
    ]
    built = (case_dir / "constant/polyMesh/boundary").exists()
    return max(times, default=0) if built else 0


def restart_every(cells: int, cores: int) -> int | None:
    """Return how many iterations apart to write restart files, or None.

    Set `SIMULATION_RESTART_SECONDS` (a cluster job: 7200) to write about that
    often by the measured pace, in hundreds so the stage switches at 300 and
    500 are written too.
    """
    seconds = float(os.environ.get(RESTART_ENV, "0") or 0)
    if seconds <= 0:
        return None
    per_iteration = cells * CORE_SECONDS_PER_CELL_ITERATION / max(cores, 1)
    return max(100, int(seconds / per_iteration) // 100 * 100)


def _solve(
    plan: CasePlan,
    cores: int,
    run_dir: Path,
    warm: bool = False,
    resume_from: int = 0,
    write_every: int | None = None,
) -> SolveOutcome:
    case = plan.case_dir
    if cores > 1 and not resume_from:
        # A warm case's only time is its start (WARM_START_ITERATION).
        _tool(case, "decomposePar", "-force", *(["-latestTime"] if warm else []))
    command = solver_command(case, cores)
    log_path = case / "log.solver"
    if not resume_from:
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
    if warm:
        # Past the ramp and the scheme switch: final settings from the start.
        stages = [None]
        write_solution(plan, after_ramp=True)
        write_schemes(plan, second_order_turbulence=True)
    for stage, stop in enumerate(stages):
        if stop is not None and stop <= resume_from:
            continue  # done before the job was requeued
        if stage >= 1:
            write_solution(plan, after_ramp=True)
        if stage == 2:
            write_schemes(plan, second_order_turbulence=True)
        write_control(
            plan, average_from=None, end_time=stop or end_time, write_every=write_every
        )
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
                    rho_cp=plan.loads.air.rho_cp,
                )
                outcome.convergence = check
                if check.decision == "settled":
                    outcome.reason = "settled"
                    _request_stop(case)
                elif check.decision == "average":
                    outcome.average_from = iteration
                    end_time = max(end_time, iteration + AVERAGE_ITERATIONS + 10)
                    write_control(
                        plan,
                        average_from=iteration,
                        end_time=end_time,
                        write_every=write_every,
                    )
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
        tail = _tail(log_path)
        raise ToolError(
            f"{SOLVER} failed:\n{tail}",
            killed=killed_for_memory(process.returncode, tail),
        )
    if cores > 1:
        _tool(case, "reconstructPar", "-latestTime")
    return outcome


def _write_results(
    plan: CasePlan,
    run_dir: Path,
    outcome: SolveOutcome,
    cores: int,
    seconds: float,
    monitor: MemoryMonitor | None = None,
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
        fields,
        openings=opening_flows(
            case, plan.openings, exhaust, window, plan.loads.air.rho_cp
        )
        or None,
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
        rho_cp=plan.loads.air.rho_cp,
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
            "speed_limited_cells": limited_cells(plan.case_dir / "log.solver"),
        },
        "yplus": _yplus(time_dir),
        "resources": _resources(run_dir, monitor, int(float(time_dir.name)), cells),
    }
    summary["checks"] = [c.as_dict() for c in run_checks(summary)]
    with gzip.open(run_dir / "slices.json.gz", "wt") as file:
        json.dump(slices, file, separators=(",", ":"))
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2))


def _resources(
    run_dir: Path, monitor: MemoryMonitor | None, iterations: int, cells: int
) -> dict:
    """Return each stage's time and peak memory so far, and the solve's pace."""
    seconds = stage_seconds(read_status(run_dir))
    peaks = {k: round(v) for k, v in (monitor.peaks_mb if monitor else {}).items()}
    solve = seconds.get("Solving")
    solve_peak = peaks.get("Solving")
    return {
        "seconds": seconds,
        "peak_mb": peaks,
        "seconds_per_iteration": round(solve / iterations, 3)
        if solve and iterations
        else None,
        "bytes_per_cell": round(solve_peak * 1e6 / cells) if solve_peak else None,
    }


def _opening_heat_w(plan: CasePlan, history: np.ndarray) -> float:
    """Return the heat carried out through openings lately (0 without any)."""
    if not plan.openings or not len(history):
        return 0.0
    flows = opening_flows(
        plan.case_dir,
        plan.openings,
        exhaust_c(history),
        rho_cp=plan.loads.air.rho_cp,
    )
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


RESTART_ENV = "SIMULATION_RESTART_SECONDS"
TOOL_PREFIX_ENV = "SIMULATION_TOOL_PREFIX"
"""Runs every OpenFOAM tool through this, e.g. `apptainer exec solver.sif
/openfoam/run` on a cluster whose Python runs outside the solver image."""
LAUNCHER_ENV = "SIMULATION_MPI_LAUNCHER"
"""Starts the parallel solver instead of `mpirun -np N`, e.g. `srun --mpi=pmix`
inside a Slurm job, which knows its nodes and ranks."""


def _prefix() -> list[str]:
    return os.environ.get(TOOL_PREFIX_ENV, "").split()


def solver_command(case: Path, cores: int) -> list[str]:
    """Return the command that runs the solver: `mpirun`, or the cluster's launcher."""
    if cores <= 1:
        return [*_prefix(), SOLVER, "-case", str(case)]
    launcher = os.environ.get(LAUNCHER_ENV, "").split()
    launcher = launcher or ["mpirun", "-np", str(cores)]
    return [*launcher, *_prefix(), SOLVER, "-case", str(case), "-parallel"]


_LIMITED = re.compile(rb"limitVelocity Limited (\d+) ")


def limited_cells(log_path: Path) -> int:
    """Return how many cells the speed limit capped in the log's last iteration."""
    with log_path.open("rb") as log:
        log.seek(0, os.SEEK_END)
        log.seek(max(0, log.tell() - LOG_TAIL_BYTES * 4))
        found = _LIMITED.findall(log.read())
    return int(found[-1]) if found else 0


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
            [*_prefix(), name, "-case", str(case), *args],
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
        )
    if result.returncode != 0:
        tail = _tail(log_path)
        raise ToolError(
            f"{name} failed:\n{tail}",
            killed=killed_for_memory(result.returncode, tail),
        )


def _tail(log_path: Path) -> str:
    text = log_path.read_text(errors="replace")
    return text[-LOG_TAIL_BYTES:]


def main() -> None:
    """Run the simulation in the folder given on the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--cores", type=int, default=os.cpu_count() or 1)
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Carry on from the latest restart files, if the case has any",
    )
    args = parser.parse_args()
    run_simulation(args.run_dir.resolve(), args.cores, resume=args.resume)


if __name__ == "__main__":
    main()
