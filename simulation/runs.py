"""Keep each CFD run in its own folder under `runs/`.

A run folder holds `format.json` (the folder's format version), `request.json`
(room, scenario, mesh), `room.yaml` (the same room, for people to read),
`source.yaml` (the room file as written, when the page sent it),
`status.json`, the OpenFOAM `case/`, and once it succeeds, `summary.json` and
`slices.json.gz`. Folders without `format.json` are version 1.
"""

import json
import os
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from simulation.case.mesh_grid import MeshPreset
from simulation.room import Room, Scenario
from simulation.rooms import room_yaml

RUNS_DIR = Path(__file__).resolve().parent.parent / "runs"

FORMAT_FILE = "format.json"
FORMAT_VERSION = 7
"""Version 2: PMV slices are null outside each model's range; the summary has
`comfort`, ISO categories and out-of-range shares. Version 3: one patch per
return grille; `history.json` has point monitors and the averaging start; the
summary has `convergence` and `yplus`. Version 4: graded grids; `grid` in the
slices and mesh preview has `x`, `y`, `z` line positions (`spacing` is the
largest cell). Version 5: volume files for the 3D replay
(`snapshots/<it>.vol.bin.gz`, `snapshots/volumes.json`, `volume.bin.gz`). Older
files read as they are. Version 6: per-point MRT; `mrt`, `dr` and `t_op`
slice fields; `metrics` and `energy.envelope_w` in the summary. Version 7: `co2`,
`age` and `rh` slice fields; `air_quality` and `openings` in the summary; volume
files include the air outside O2 doors."""
# Bump when a run file's shape changes, and add a reader for the old shape.

RunState = Literal["queued", "running", "succeeded", "failed", "stopped"]
FINISHED: tuple[RunState, ...] = ("succeeded", "failed", "stopped")


class TerminalTag(BaseModel):
    """A drill-down run's place in a terminal (part 08)."""

    terminal: str
    space: str
    scenario: str | None = None
    network_room_c: float
    """The network's occupied temperature for the space before this run."""
    network_flows: dict[str, float] = {}
    """The network's exchange through each of the space's openings, m³/s."""


class RunRequest(BaseModel):
    """What to simulate."""

    room: Room
    scenario: Scenario
    mesh: MeshPreset = "coarse"
    turbulence: Literal["rng", "realizable"] = Field(
        default="rng",
        description="RNG k-epsilon, or realizable k-epsilon for comparison",
    )
    scenario_name: str | None = Field(
        default=None, description="The named scenario in the room file, if any"
    )
    warm_start_from: str | None = Field(
        default=None,
        pattern=r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$",
        description="Start from this run's result when the mesh is the same",
    )
    terminal: TerminalTag | None = Field(
        default=None, description="Set for a terminal drill-down run"
    )
    source_yaml: str | None = Field(
        default=None,
        exclude=True,
        max_length=1_000_000,
        description="The room file as written; saved as `source.yaml`",
    )


class StageTime(BaseModel):
    """When one stage of a run started and finished."""

    name: str
    started_at: str
    finished_at: str | None = None
    peak_mb: float | None = None


class RunStatus(BaseModel):
    """Where a run is up to."""

    id: str
    room_name: str
    mesh: MeshPreset
    scenario_name: str | None = None
    state: RunState = "queued"
    stage: str = "Queued"
    progress: float = 0.0
    iteration: int = 0
    error: str | None = None
    stages: list[StageTime] = []
    created_at: str
    updated_at: str
    finished_at: str | None = None


def runs_dir_or_default(runs_dir: Path | None) -> Path:
    """Return `runs_dir`, or the demo's `runs/` folder when it's None."""
    return runs_dir if runs_dir is not None else RUNS_DIR


def utc_now() -> str:
    """Return the current time as an ISO 8601 string."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def create_run(
    request: RunRequest, runs_dir: Path | None = None, state: RunState = "queued"
) -> RunStatus:
    """Make a run folder with its request and status.

    A run started from the command line is created `running`, so the page's
    queue, which picks up `queued` runs when it starts, never runs it as well.
    """
    run_id = f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
    folder = runs_dir_or_default(runs_dir) / run_id
    folder.mkdir(parents=True)
    (folder / FORMAT_FILE).write_text(json.dumps({"version": FORMAT_VERSION}))
    (folder / "request.json").write_text(request.model_dump_json(indent=2))
    (folder / "room.yaml").write_text(room_yaml(request.room))
    if request.source_yaml:
        (folder / "source.yaml").write_text(request.source_yaml)
    now = utc_now()
    status = RunStatus(
        id=run_id,
        room_name=request.room.name,
        mesh=request.mesh,
        scenario_name=request.scenario_name,
        state=state,
        created_at=now,
        updated_at=now,
    )
    write_status(folder, status)
    return status


def read_format_version(folder: Path) -> int:
    """Return a run folder's format version; 1 when it has no `format.json`."""
    path = folder / FORMAT_FILE
    return int(json.loads(path.read_text())["version"]) if path.exists() else 1


def read_request(folder: Path) -> RunRequest:
    """Return a run's request."""
    return RunRequest.model_validate_json((folder / "request.json").read_text())


def read_status(folder: Path) -> RunStatus:
    """Return a run's status."""
    return RunStatus.model_validate_json((folder / "status.json").read_text())


def write_status(folder: Path, status: RunStatus) -> None:
    """Replace a run's status in one step, so readers never see half a file."""
    partial = folder / "status.json.partial"
    partial.write_text(status.model_dump_json(indent=2))
    os.replace(partial, folder / "status.json")


def update_status(folder: Path, **changes: object) -> RunStatus:
    """Change some status fields and stamp `updated_at`."""
    status = read_status(folder).model_copy(update={**changes, "updated_at": utc_now()})
    if status.state in FINISHED and status.finished_at is None:
        status = status.model_copy(update={"finished_at": status.updated_at})
    write_status(folder, status)
    return status


def begin_stage(folder: Path, name: str, **changes: object) -> RunStatus:
    """Finish the current stage, if any, and start the next one."""
    now = utc_now()
    stages = [
        s if s.finished_at else s.model_copy(update={"finished_at": now})
        for s in read_status(folder).stages
    ]
    stages.append(StageTime(name=name, started_at=now))
    return update_status(folder, stage=name, stages=stages, **changes)


def finish_stages(folder: Path, **changes: object) -> RunStatus:
    """Finish the current stage and record the run's final state."""
    now = utc_now()
    stages = [
        s if s.finished_at else s.model_copy(update={"finished_at": now})
        for s in read_status(folder).stages
    ]
    return update_status(folder, stages=stages, **changes)


def record_peaks(folder: Path, peaks_mb: dict[str, float]) -> RunStatus:
    """Write each stage's peak memory into the run's status."""
    stages = [
        s.model_copy(update={"peak_mb": peaks_mb.get(s.name, s.peak_mb)})
        for s in read_status(folder).stages
    ]
    return update_status(folder, stages=stages)


def stage_seconds(status: RunStatus) -> dict[str, float]:
    """Return how long each finished stage took."""
    return {
        s.name: round(
            (
                datetime.fromisoformat(s.finished_at)
                - datetime.fromisoformat(s.started_at)
            ).total_seconds(),
            1,
        )
        for s in status.stages
        if s.finished_at
    }


def read_summary(folder: Path) -> dict | None:
    """Return a run's summary, or None before it succeeds."""
    path = folder / "summary.json"
    return json.loads(path.read_text()) if path.exists() else None


def list_runs(runs_dir: Path | None = None) -> list[RunStatus]:
    """Return every run, newest first."""
    runs_dir = runs_dir_or_default(runs_dir)
    if not runs_dir.exists():
        return []
    statuses = [
        read_status(folder)
        for folder in runs_dir.iterdir()
        if (folder / "status.json").exists()
    ]
    return sorted(statuses, key=lambda s: s.created_at, reverse=True)


def run_folder(run_id: str, runs_dir: Path | None = None) -> Path:
    """Return a run's folder.

    Raises:
        KeyError: No run has this id.
    """
    folder = runs_dir_or_default(runs_dir) / run_id
    if not run_id.replace("-", "").isalnum() or not (folder / "status.json").exists():
        raise KeyError(run_id)
    return folder


def delete_run(run_id: str, runs_dir: Path | None = None) -> None:
    """Delete a run's folder."""
    shutil.rmtree(run_folder(run_id, runs_dir))
