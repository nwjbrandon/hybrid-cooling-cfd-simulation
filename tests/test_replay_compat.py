"""Old runs must keep replaying: load saved run folders through today's routes.

The fixtures under `fixtures/runs/` were saved from `main` at 0d0e855 (format
version 1). Each stage of the page's six-step replay reads these routes:
Room and loads (run detail), Grid, Air cells and sources, Mesh and openings
(mesh), Solve (history, snapshots), Comfort (summary, slices).
"""

import gzip
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
from simulation import runs
from simulation.runs import read_format_version

FIXTURES = Path(__file__).parent / "fixtures" / "runs"
RUN_FIXTURES = sorted(FIXTURES.iterdir())


class _IdleQueue:
    def start(self):
        pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "RUNS_DIR", tmp_path)
    monkeypatch.setattr(main, "queue", _IdleQueue())
    for fixture in RUN_FIXTURES:
        shutil.copytree(fixture, tmp_path / fixture.name)
    with TestClient(main.app) as test_client:
        yield test_client


def _gz(response) -> dict:
    assert response.status_code == 200, response.text
    # TestClient decodes `Content-Encoding: gzip` itself.
    try:
        return response.json()
    except UnicodeDecodeError:
        return json.loads(gzip.decompress(response.content))


def test_there_are_fixtures_for_each_old_room():
    assert {f.name for f in RUN_FIXTURES} >= {"v1-meeting", "v1-office"}


@pytest.mark.parametrize("fixture", RUN_FIXTURES, ids=lambda p: p.name)
def test_old_run_replays_all_six_stages(client, fixture):
    run_id = fixture.name
    assert read_format_version(fixture) == 1

    # Room and loads
    detail = client.get(f"/api/runs/{run_id}").json()
    assert detail["status"]["state"] == "succeeded"
    assert detail["request"]["room"]["supplies"]
    assert detail["summary"]["occupied"]

    # Grid, Air cells and sources, Mesh and openings
    mesh = _gz(client.get(f"/api/runs/{run_id}/mesh"))
    assert {"grid", "kinds", "sources", "patches", "air_cells"} <= set(mesh)

    # Solve
    history = client.get(f"/api/runs/{run_id}/history").json()
    assert len(history["iterations"]) == len(history["outlet_c"]) > 0
    iterations = client.get(f"/api/runs/{run_id}/snapshots").json()
    assert len(iterations) == 3
    for iteration in iterations:
        snap = _gz(client.get(f"/api/runs/{run_id}/snapshots/{iteration}"))
        assert snap["iteration"] == iteration
        assert {"plan", "section"} <= set(snap)

    # Comfort
    slices = _gz(client.get(f"/api/runs/{run_id}/slices"))
    assert {"grid", "plan", "section"} <= set(slices)


def test_old_runs_have_no_volumes_but_still_answer(client):
    for fixture in RUN_FIXTURES:
        listing = client.get(f"/api/runs/{fixture.name}/volumes").json()
        assert listing == {"iterations": [], "final": False}
        assert client.get(f"/api/runs/{fixture.name}/volume").status_code == 404


def test_old_runs_are_listed(client):
    listed = {r["status"]["id"] for r in client.get("/api/runs").json()}
    assert listed >= {f.name for f in RUN_FIXTURES}
