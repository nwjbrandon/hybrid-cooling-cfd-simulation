"""Serve the simulation demo: the web page, the instant estimate and CFD runs."""

import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from simulation.case.mesh_grid import grid_for_room
from simulation.case.mesh_preview import MESH_FILE
from simulation.case.snapshots import HISTORY_FILE, INDEX_FILE, SNAPSHOTS_DIR
from simulation.estimate_room import estimate_room
from simulation.room import Room, Scenario
from simulation.room_text import MAX_BYTES
from simulation.rooms import (
    RoomFileError,
    find_room,
    list_rooms,
    parse_room,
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
)

PAGE = Path(__file__).resolve().parent / "index.html"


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


@app.get("/api/rooms")
def rooms() -> list[dict]:
    """Return every library room with its default scenario."""
    return [
        {"room": room, "scenario": room.default_scenario()} for room in list_rooms()
    ]


@app.post(
    "/api/rooms/check",
    openapi_extra={
        "requestBody": {
            "content": {"text/yaml": {"schema": {"type": "string"}}},
            "required": True,
        }
    },
)
async def check_room(request: Request) -> dict:
    """Validate an uploaded room file (YAML or JSON).

    Returns the room, its default scenario and mesh sizes. A bad file gets a
    422 whose details give each problem's line and column.
    """
    body = await request.body()
    if len(body) > MAX_BYTES:
        raise HTTPException(413, "Room files are limited to 1 MB")
    try:
        room = parse_room(body.decode("utf-8", errors="replace"), "upload")
    except RoomFileError as error:
        raise HTTPException(422, _problems(error)) from error
    return {
        "room": room,
        "scenario": room.default_scenario(),
        "cells": {
            preset: grid_for_room(room, preset).cell_count
            for preset in ("coarse", "medium", "fine")
        },
    }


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


def _problems(error: RoomFileError) -> list[dict]:
    """Shape room-file problems like FastAPI's validation details, plus positions."""
    return [
        {
            "loc": ["body", *problem["path"]],
            "msg": problem["message"]
            + (f" (line {problem['line']})" if problem["line"] else ""),
            "line": problem["line"],
            "column": problem["column"],
        }
        for problem in error.problems
    ]


@app.post("/api/estimate")
def estimate(request: EstimateRequest) -> dict:
    """Return the instant well-mixed estimate."""
    try:
        return asdict(estimate_room(request.room, request.scenario))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.get("/api/runs")
def runs() -> list[dict]:
    """Return every run, newest first, with its summary once it has one."""
    return [
        {"status": status, "summary": read_summary(run_folder(status.id))}
        for status in list_runs()
    ]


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
