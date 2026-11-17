"""Serve the simulation demo: the web page, the instant estimate and CFD runs."""

import json
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from typing import get_args

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel, Field

from simulation import rooms as rooms_module
from simulation.case.mesh_grid import MeshPreset, grid_for_room
from simulation.case.mesh_preview import MESH_FILE
from simulation.case.snapshots import (
    FINAL_VOLUME_FILE,
    HISTORY_FILE,
    INDEX_FILE,
    SNAPSHOTS_DIR,
    VOLUMES_FILE,
)
from simulation.cluster import plan_cluster
from simulation.estimate_room import estimate_room
from simulation.import_dxf import DxfImportError, import_dxf_text
from simulation.report import build_report
from simulation.room import Room, Scenario
from simulation.room_checks import check_room as check_room_layout
from simulation.room_edit import MAX_OPS, EditError, apply_edits
from simulation.room_source import ResolvedRoom, resolve_text
from simulation.room_text import MAX_BYTES
from simulation.rooms import (
    RoomFileError,
    find_room,
    list_library,
    room_yaml,
)
from simulation.run_queue import RunQueue
from simulation.runs import (
    RunRequest,
    RunStatus,
    create_run,
    delete_run,
    list_runs,
    read_request,
    read_status,
    read_summary,
    run_folder,
    runs_dir_or_default,
)
from simulation.surrogate import Surrogate, preview, surrogate_path
from simulation.terminal import (
    ResolvedTerminal,
    TerminalError,
    TerminalScenario,
    find_terminal_file,
    load_terminal,
    read_terminal,
    terminal_files,
    world,
)
from simulation.terminal_case import air_cells, terminal_room
from simulation.terminal_drill import drill_request, find_drills
from simulation.terminal_network import Network, occupied_top_m

PAGE = Path(__file__).resolve().parent / "index.html"
TERMINAL_PAGE = PAGE.parent / "terminal.html"


def _cores() -> int:
    configured = os.environ.get("SIMULATION_MAX_CORES", "")
    return int(configured) if configured else (os.cpu_count() or 1)


queue = RunQueue(cores=_cores())


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Start the run queue with the app."""
    queue.start()
    yield


app = FastAPI(title="Hybrid cooling simulation", lifespan=lifespan)


class EstimateRequest(BaseModel):
    """A room and the scenario to estimate it under."""

    room: Room
    scenario: Scenario


class RunDetail(BaseModel):
    """A run's status, request and summary."""

    status: RunStatus
    request: RunRequest
    summary: dict | None


@app.get("/", include_in_schema=False)
def page() -> FileResponse:
    """Return the web page."""
    return FileResponse(PAGE)


@app.get("/terminal", include_in_schema=False)
def terminal_page() -> FileResponse:
    """Return the terminal view."""
    return FileResponse(TERMINAL_PAGE)


class TerminalWhatIf(BaseModel):
    """A terminal scenario and the page's changes on top of it."""

    scenario: str | None = None
    adjust: TerminalScenario = TerminalScenario()


class DrillRequest(BaseModel):
    """Run CFD of one terminal space with the network's boundaries."""

    scenario: str | None = None
    mesh: MeshPreset = "facility"


@app.get("/api/terminals")
def terminals() -> list[dict]:
    """Return the library's terminals."""
    found = []
    for path in terminal_files():
        try:
            terminal = read_terminal(path)
        except TerminalError:
            continue
        found.append(
            {
                "id": terminal.id,
                "name": terminal.name,
                "description": terminal.description,
                "spaces": len(terminal.spaces),
                "scenarios": list(terminal.scenarios),
            }
        )
    return found


@app.get("/api/terminals/{terminal_id}")
def terminal_layout(terminal_id: str, scenario: str | None = None) -> dict:
    """Return a terminal's plan, connections and its network answer."""
    resolved = _terminal(terminal_id, scenario)
    origins = {s.id: s.origin for s in resolved.terminal.spaces}
    spaces = []
    for space in resolved.terminal.spaces:
        room = resolved.rooms[space.id]
        o = space.origin
        spaces.append(
            {
                "id": space.id,
                "name": room.name,
                "origin": o,
                "height_m": room.height_m,
                "occupied_top_m": occupied_top_m(room),
                "footprint": [[x + o[0], y + o[1]] for x, y in room.footprint],
                "supply_m3_h": round(sum(s.flow_m3_h for s in room.supplies)),
                "people": round(resolved.scenarios[space.id].people),
            }
        )
    connections = []
    for link in resolved.links:
        opening = link.a.opening
        centre = world(opening.centre, origins[link.a.space])
        connections.append(
            {
                "name": link.name,
                "a": link.a.space,
                "b": link.b.space if link.b else "outdoors",
                "centre": centre,
                "width_m": opening.width_m(),
                "height_m": opening.height_m(),
                "along_x": opening.size[0] >= opening.size[1],
                "open_fraction": link.open_fraction,
            }
        )
    return {
        "id": resolved.terminal.id,
        "name": resolved.terminal.name,
        "description": resolved.terminal.description,
        "outdoor_c": resolved.outdoor_c,
        "scenarios": list(resolved.terminal.scenarios),
        "spaces": spaces,
        "connections": connections,
        "network": _network(resolved),
    }


@app.get("/api/terminals/{terminal_id}/whole")
def terminal_whole(
    terminal_id: str, scenario: str | None = None, mesh: MeshPreset = "facility"
) -> dict:
    """Return what the whole terminal as one CFD case takes on the cluster."""
    room = _whole(terminal_id, scenario)
    grid = grid_for_room(room, mesh)
    plan = plan_cluster(air_cells(room, grid), grid.cell_count)
    return {
        "mesh": mesh,
        "grid_cells": grid.cell_count,
        **plan.as_dict(),
        "describe": plan.describe(),
        "partitions": len(room.partitions),
        "openings": len(room.openings),
    }


@app.get("/api/terminals/{terminal_id}/whole.yaml")
def terminal_whole_yaml(terminal_id: str, scenario: str | None = None) -> Response:
    """Return the whole terminal as one room file, to run with `simulate`."""
    room = _whole(terminal_id, scenario)
    return Response(
        room_yaml(room),
        media_type="text/yaml",
        headers={"Content-Disposition": f'attachment; filename="{room.id}.yaml"'},
    )


def _whole(terminal_id: str, scenario: str | None) -> Room:
    try:
        return terminal_room(_terminal(terminal_id, scenario))
    except TerminalError as error:
        raise HTTPException(422, str(error)) from error


@app.post("/api/terminals/{terminal_id}/network")
def terminal_network(terminal_id: str, what_if: TerminalWhatIf) -> dict:
    """Solve the network under a scenario and the page's changes (under a second)."""
    return _network(_terminal(terminal_id, what_if.scenario, what_if.adjust))


@app.post("/api/terminals/{terminal_id}/spaces/{space_id}/drill", status_code=202)
def terminal_drill(terminal_id: str, space_id: str, body: DrillRequest) -> RunStatus:
    """Queue CFD of one space with its openings' air from the network."""
    resolved = _terminal(terminal_id, body.scenario)
    drills = find_drills(resolved.terminal.id, body.scenario)
    try:
        request, _ = drill_request(resolved, space_id, body.mesh, drills)
    except KeyError as error:
        raise HTTPException(404, f"No space {space_id}") from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    status = create_run(request)
    queue.submit(status.id)
    return status


def _terminal(
    terminal_id: str,
    scenario: str | None = None,
    adjust: TerminalScenario | None = None,
) -> ResolvedTerminal:
    try:
        path = find_terminal_file(terminal_id)
    except KeyError as error:
        raise HTTPException(404, f"No terminal {terminal_id}") from error
    try:
        return load_terminal(path, scenario, adjust=adjust)
    except TerminalError as error:
        raise HTTPException(422, str(error)) from error


def _network(resolved: ResolvedTerminal) -> dict:
    drills = find_drills(resolved.terminal.id, resolved.scenario_name)
    result = Network(resolved, drills).solve()
    return asdict(result)


@app.get("/api/rooms")
def rooms() -> list[dict]:
    """Return every library room with its default and named scenarios."""
    return [
        {**_resolved_body(resolved), "file": path.name, "source": path.read_text()}
        for path, resolved in list_library()
    ]


TEXT_BODY = {
    "requestBody": {
        "content": {"text/yaml": {"schema": {"type": "string"}}},
        "required": True,
    }
}


@app.post("/api/rooms/check", openapi_extra=TEXT_BODY)
async def check_room(request: Request) -> dict:
    """Validate an uploaded room file (YAML or JSON).

    Returns the resolved room, its scenarios, warnings and mesh sizes. A bad
    file gets a 422 whose details give each problem's line and column.
    """
    text = await _text_body(request)
    try:
        resolved = resolve_text(text, "upload")
    except RoomFileError as error:
        raise HTTPException(422, _problems(error)) from error
    return _resolved_body(resolved)


@app.post("/api/rooms/resolve", openapi_extra=TEXT_BODY)
async def resolve_room(request: Request) -> dict:
    """Resolve room-file text as it's being edited.

    Always answers 200: `problems` lists errors with line and column (empty
    when the text is a valid room), and the rest is filled in when it is.
    """
    text = await _text_body(request)
    try:
        resolved = resolve_text(text, "editor")
    except RoomFileError as error:
        return {"ok": False, "problems": _problems(error)}
    body = _resolved_body(resolved)
    try:
        body["estimate"] = asdict(estimate_room(resolved.room, resolved.scenario))
    except ValueError as error:
        body["estimate"] = None
        body["warnings"].append({"message": str(error), "item": None})
    return {"ok": True, "problems": [], **body}


class RoomEdit(BaseModel):
    """Room-file text and editor changes to apply to it, in order."""

    text: str = Field(max_length=1_000_000)
    ops: list[dict] = Field(max_length=MAX_OPS)


@app.post("/api/rooms/edit")
def edit_room(edit: RoomEdit) -> dict:
    """Apply room-editor changes to the YAML, keeping comments and structure.

    Answers 200 with the new text and the resolved room, or `ok: false` with
    the reason, so the editor keeps the last good text.
    """
    try:
        text, resolved, added = apply_edits(edit.text, edit.ops)
    except EditError as error:
        problems = [
            {
                "msg": p["message"] + _where(p),
                "line": p["line"],
                "column": p["column"],
                "file": p.get("file"),
            }
            for p in error.problems
        ]
        return {"ok": False, "message": str(error), "problems": problems}
    body = _resolved_body(resolved)
    try:
        body["estimate"] = asdict(estimate_room(resolved.room, resolved.scenario))
    except ValueError:
        body["estimate"] = None
    return {"ok": True, "text": text, "added": added, "problems": [], **body}


SAVE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}\.yaml")


@app.post("/api/rooms/save", openapi_extra=TEXT_BODY)
async def save_room(name: str, request: Request) -> dict:
    """Save room-file text to the library as `rooms/NAME`.

    Only plain names in the library folder are allowed (no paths), and only a
    file that resolves to a valid room is written.
    """
    if not SAVE_NAME.fullmatch(name):
        raise HTTPException(
            422, "Name the file like level-7-east.yaml (lower case, digits, dashes)"
        )
    text = await _text_body(request)
    try:
        resolved = resolve_text(text, name)
    except RoomFileError as error:
        raise HTTPException(422, _problems(error)) from error
    path = rooms_module.ROOMS_DIR / name
    for other_path, other in list_library():
        if other.room.id == resolved.room.id and other_path.name != name:
            raise HTTPException(
                409, f"{other_path.name} already has the id {resolved.room.id}"
            )
    path.write_text(text)
    return {"file": name, "room": resolved.room}


@app.get("/api/rooms/{room_id}/source")
def room_source_text(room_id: str) -> Response:
    """Return a library room's file as written, for the editor."""
    for path, resolved in list_library():
        if resolved.room.id == room_id:
            return Response(path.read_text(), media_type="text/yaml; charset=utf-8")
    raise HTTPException(404, "No such room")


def _resolved_body(resolved: ResolvedRoom) -> dict:
    room = resolved.room
    return {
        "room": room,
        "scenario": resolved.scenario,
        "scenarios": [
            {"name": s.name, "scenario": s.scenario, "room": s.room}
            for s in resolved.scenarios
        ],
        "warnings": [
            {"message": w.message, "item": w.item} for w in check_room_layout(room)
        ],
        "origins": [
            {
                "list": key,
                "name": name,
                "file": source.pos.file if source.pos else None,
                "line": source.pos.line if source.pos else None,
                "from_pattern": source.from_pattern,
            }
            for (key, name), source in resolved.sources.items()
        ],
        "cells": {
            preset: grid_for_room(room, preset).cell_count
            for preset in get_args(MeshPreset)
        },
    }


async def _text_body(request: Request) -> str:
    body = await request.body()
    if len(body) > MAX_BYTES:
        raise HTTPException(413, "Room files are limited to 1 MB")
    return body.decode("utf-8", errors="replace")


MAX_DXF_BYTES = 20_000_000


@app.post("/api/rooms/import-dxf", openapi_extra=TEXT_BODY)
async def import_plan(
    request: Request, height_m: float, name: str = "Imported plan"
) -> dict:
    """Turn an uploaded DXF plan into room-file YAML for review (part 07).

    Answers 422 with the reason when the drawing can't become a room.
    """
    body = await request.body()
    if len(body) > MAX_DXF_BYTES:
        raise HTTPException(413, "Plans are limited to 20 MB")
    if not 1.5 < height_m <= 40:
        raise HTTPException(422, "height_m must be over 1.5 and at most 40")
    room_id = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "imported-plan"
    try:
        text = import_dxf_text(
            body.decode("utf-8", errors="replace"),
            "the uploaded plan",
            room_id=room_id,
            name=name,
            height_m=height_m,
        )
    except DxfImportError as error:
        raise HTTPException(422, str(error)) from error
    return {"text": text}


@app.get("/api/rooms/{room_id}.yaml")
def room_file(room_id: str) -> Response:
    """Return a library room as YAML."""
    try:
        room = find_room(room_id)
    except KeyError as error:
        raise HTTPException(404, "No such room") from error
    return _yaml_response(room)


@app.post("/api/rooms/yaml")
def room_as_yaml(room: Room) -> Response:
    """Return any room (an uploaded or run's room) as YAML, for **Download room**."""
    return _yaml_response(room)


def _yaml_response(room: Room) -> Response:
    return Response(
        room_yaml(room),
        media_type="text/yaml; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{room.id}.yaml"'},
    )


def _where(problem: dict) -> str:
    if not problem["line"]:
        return ""
    in_file = f"{problem['file']}, " if problem.get("file") else ""
    return f" ({in_file}line {problem['line']})"


def _problems(error: RoomFileError) -> list[dict]:
    """Shape room-file problems like FastAPI's validation details, plus positions."""
    return [
        {
            "loc": ["body", *problem["path"]],
            "msg": problem["message"] + _where(problem),
            "file": problem.get("file"),
            "line": problem["line"],
            "column": problem["column"],
        }
        for problem in error.problems
    ]


@app.post("/api/estimate")
def estimate(request: EstimateRequest) -> dict:
    """Return the instant well-mixed estimate, and the surrogate's if there is one."""
    try:
        result = asdict(estimate_room(request.room, request.scenario))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    for mesh in get_args(MeshPreset):
        path = surrogate_path(request.room.id, mesh)
        if path.exists():
            result["surrogate"] = preview(_surrogate(path), request.scenario)
            break
    return result


@lru_cache(maxsize=8)
def _surrogate_at(path: Path, modified: float) -> Surrogate:
    del modified  # part of the cache key: a rebuilt file is read again
    return Surrogate.load(path)


def _surrogate(path: Path) -> Surrogate:
    return _surrogate_at(path, path.stat().st_mtime)


@app.get("/api/runs")
def runs() -> list[dict]:
    """Return every run, newest first, with its summary once it has one."""
    return [
        {"status": status, "summary": read_summary(run_folder(status.id))}
        for status in list_runs()
    ]


@app.get("/api/sweeps")
def sweeps() -> list[dict]:
    """Return the saved sweeps, minimum-supply and fan-first results, newest first."""
    folder = runs_dir_or_default(None) / "sweeps"
    files = sorted(folder.glob("*.json"), reverse=True) if folder.exists() else []
    return [{"name": f.stem, **json.loads(f.read_text())} for f in files[:50]]


@app.post("/api/runs", status_code=202)
def start_run(request: RunRequest) -> RunStatus:
    """Queue a CFD run."""
    status = create_run(request)
    queue.submit(status.id)
    return status


@app.get("/api/runs/{run_id}")
def run(run_id: str) -> RunDetail:
    """Return one run's status, request and summary."""
    folder = _folder(run_id)
    return RunDetail(
        status=read_status(folder),
        request=read_request(folder),
        summary=read_summary(folder),
    )


@app.get("/api/runs/{run_id}/report")
def report(run_id: str) -> HTMLResponse:
    """Return a finished run's one-page report, printable to PDF (part 09)."""
    folder = _folder(run_id)
    try:
        return HTMLResponse(build_report(folder))
    except (ValueError, FileNotFoundError) as error:
        raise HTTPException(404, "This run has no results yet") from error


@app.get("/api/runs/{run_id}/slices")
def slices(run_id: str) -> Response:
    """Return a finished run's slices, gzipped JSON."""
    return _gzip_file(_folder(run_id) / "slices.json.gz", "This run has no results yet")


@app.get("/api/runs/{run_id}/mesh")
def mesh(run_id: str) -> Response:
    """Return the run's mesh preview: grid, cell kinds per slice, sources, patches."""
    return _gzip_file(_folder(run_id) / MESH_FILE, "The mesh isn't planned yet")


@app.get("/api/runs/{run_id}/history")
def history(run_id: str) -> Response:
    """Return the outlet temperature and energy balance by iteration."""
    path = _folder(run_id) / HISTORY_FILE
    if not path.exists():
        raise HTTPException(404, "The solver hasn't started yet")
    return Response(path.read_bytes(), media_type="application/json")


@app.get("/api/runs/{run_id}/snapshots")
def snapshots(run_id: str) -> list[int]:
    """Return the iterations that have a snapshot, in order."""
    path = _folder(run_id) / SNAPSHOTS_DIR / INDEX_FILE
    return json.loads(path.read_text()) if path.exists() else []


@app.get("/api/runs/{run_id}/snapshots/{iteration}")
def snapshot(run_id: str, iteration: int) -> Response:
    """Return the temperature and air speed slices at one iteration."""
    path = _folder(run_id) / SNAPSHOTS_DIR / f"{iteration}.json.gz"
    return _gzip_file(path, "No snapshot at that iteration")


@app.get("/api/runs/{run_id}/volumes")
def volumes(run_id: str) -> dict:
    """Return the snapshot iterations with a volume, and whether there's a final one."""
    folder = _folder(run_id)
    path = folder / SNAPSHOTS_DIR / VOLUMES_FILE
    return {
        "iterations": json.loads(path.read_text()) if path.exists() else [],
        "final": (folder / FINAL_VOLUME_FILE).exists(),
    }


@app.get("/api/runs/{run_id}/snapshots/{iteration}/volume")
def snapshot_volume(run_id: str, iteration: int) -> Response:
    """Return the air's T and U at one iteration as a volume file (binary, gzip)."""
    path = _folder(run_id) / SNAPSHOTS_DIR / f"{iteration}.vol.bin.gz"
    return _binary_gzip(
        path, "No volume at that iteration (runs before format 5 have none)"
    )


@app.get("/api/runs/{run_id}/volume")
def final_volume(run_id: str) -> Response:
    """Return the final result as a volume file, at full resolution."""
    path = _folder(run_id) / FINAL_VOLUME_FILE
    return _binary_gzip(
        path, "This run has no final volume (backfill_volume can add one)"
    )


def _binary_gzip(path: Path, missing: str) -> Response:
    if not path.exists():
        raise HTTPException(404, missing)
    return Response(
        path.read_bytes(),
        media_type="application/octet-stream",
        headers={"Content-Encoding": "gzip"},
    )


@app.get("/api/runs/{run_id}/log")
def log(run_id: str) -> Response:
    """Return the end of a run's solver log, for a failed or slow run."""
    case = _folder(run_id) / "case"
    logs = sorted(case.glob("log.*"), key=lambda p: p.stat().st_mtime)
    text = logs[-1].read_text(errors="replace")[-20000:] if logs else "No logs yet"
    return Response(text, media_type="text/plain")


@app.post("/api/runs/{run_id}/stop")
def stop(run_id: str) -> RunStatus:
    """Stop a running or queued run."""
    folder = _folder(run_id)
    queue.stop(run_id)
    return read_status(folder)


@app.delete("/api/runs/{run_id}", status_code=204)
def remove(run_id: str) -> None:
    """Stop a run if needed, then delete its folder."""
    _folder(run_id)
    queue.stop(run_id)
    delete_run(run_id)


def _gzip_file(path: Path, missing: str) -> Response:
    if not path.exists():
        raise HTTPException(404, missing)
    return Response(
        path.read_bytes(),
        media_type="application/json",
        headers={"Content-Encoding": "gzip"},
    )


def _folder(run_id: str) -> Path:
    try:
        return run_folder(run_id)
    except KeyError as error:
        raise HTTPException(404, "No such run") from error
