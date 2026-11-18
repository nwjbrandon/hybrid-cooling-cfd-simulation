import gzip
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

import main
from simulation import runs
from simulation.case.mesh_grid import grid_for_room
from simulation.room import Room
from simulation.rooms import find_room, room_yaml
from simulation.runs import run_folder, update_status


class FakeQueue:
    def __init__(self):
        self.submitted, self.stopped = [], []

    def start(self):
        pass

    def submit(self, run_id):
        self.submitted.append(run_id)

    def stop(self, run_id):
        self.stopped.append(run_id)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "RUNS_DIR", tmp_path)
    fake = FakeQueue()
    monkeypatch.setattr(main, "queue", fake)
    with TestClient(main.app) as test_client:
        test_client.fake = fake
        yield test_client


@pytest.fixture
def office():
    room = find_room("office-level-6")
    return {"room": room.model_dump(), "scenario": room.default_scenario().model_dump()}


def test_page_and_rooms(client):
    assert "Hybrid cooling simulation" in client.get("/").text
    rooms = client.get("/api/rooms").json()
    assert {"room", "scenario"} <= set(rooms[0])


def test_check_room(client, office):
    body = client.post("/api/rooms/check", json=office["room"]).json()
    room = find_room("office-level-6")
    assert body["cells"]["coarse"] == grid_for_room(room, "coarse").cell_count
    bad = office["room"] | {"returns": []}
    assert client.post("/api/rooms/check", json=bad).status_code == 422


def test_check_room_accepts_yaml(client, office):
    text = room_yaml(find_room("office-level-6"))
    response = client.post(
        "/api/rooms/check", content=text, headers={"Content-Type": "text/yaml"}
    )
    assert response.status_code == 200
    assert Room.model_validate(response.json()["room"]) == find_room("office-level-6")


def test_check_room_reports_positions(client):
    text = room_yaml(find_room("meeting-room")).replace(
        "flow_m3_h: 600", "flow_m3_h: -600"
    )
    response = client.post("/api/rooms/check", content=text)
    assert response.status_code == 422
    (detail,) = response.json()["detail"]
    assert detail["loc"] == ["body", "supplies", 0, "flow_m3_h"]
    assert "flow_m3_h: -600" in text.splitlines()[detail["line"] - 1]
    unsafe = client.post("/api/rooms/check", content="a: &x 1\nb: *x\n")
    assert unsafe.status_code == 422
    assert "anchors" in unsafe.json()["detail"][0]["msg"]


def test_check_room_refuses_huge_uploads(client):
    response = client.post("/api/rooms/check", content="#" * 1_000_001)
    assert response.status_code == 413


def test_download_room_as_yaml_round_trips(client, office):
    library = client.get("/api/rooms/office-level-6.yaml")
    assert library.status_code == 200
    assert library.headers["content-type"].startswith("text/yaml")
    posted = client.post("/api/rooms/yaml", json=office["room"])
    assert posted.text == library.text
    back = client.post("/api/rooms/check", content=posted.text).json()
    assert Room.model_validate(back["room"]) == find_room("office-level-6")
    assert client.get("/api/rooms/nope.yaml").status_code == 404


def test_estimate(client, office):
    body = client.post("/api/estimate", json=office).json()
    assert 20 < body["room_c"] < 25
    assert body["verdict"]


def test_estimate_without_cooling_is_422(client, office):
    room = office["room"] | {"external_walls": []}
    scenario = office["scenario"] | {"supply_flow_m3_h": 0}
    response = client.post("/api/estimate", json={"room": room, "scenario": scenario})
    assert response.status_code == 422


def test_run_lifecycle(client, office):
    status = client.post("/api/runs", json=office | {"mesh": "coarse"}).json()
    run_id = status["id"]
    assert client.fake.submitted == [run_id]
    assert client.get("/api/runs").json()[0]["status"]["id"] == run_id
    assert client.get(f"/api/runs/{run_id}/slices").status_code == 404
    assert client.get(f"/api/runs/{run_id}/log").text == "No logs yet"
    assert client.get(f"/api/runs/{run_id}/mesh").status_code == 404
    assert client.get(f"/api/runs/{run_id}/history").status_code == 404
    assert client.get(f"/api/runs/{run_id}/snapshots").json() == []
    assert client.get(f"/api/runs/{run_id}/snapshots/100").status_code == 404

    folder = run_folder(run_id)
    with gzip.open(folder / "slices.json.gz", "wt") as file:
        json.dump({"plan": {}}, file)
    (folder / "summary.json").write_text('{"cells": 1}')
    (folder / "history.json").write_text('{"iterations": [10]}')
    (folder / "snapshots").mkdir()
    (folder / "snapshots/index.json").write_text("[100]")
    with gzip.open(folder / "snapshots/100.json.gz", "wt") as file:
        json.dump({"iteration": 100}, file)
    with gzip.open(folder / "mesh.json.gz", "wt") as file:
        json.dump({"patches": None}, file)
    update_status(folder, state="succeeded")
    detail = client.get(f"/api/runs/{run_id}").json()
    assert detail["summary"] == {"cells": 1}
    assert client.get(f"/api/runs/{run_id}/slices").json() == {"plan": {}}
    assert client.get(f"/api/runs/{run_id}/history").json() == {"iterations": [10]}
    assert client.get(f"/api/runs/{run_id}/snapshots").json() == [100]
    snapshot = client.get(f"/api/runs/{run_id}/snapshots/100").json()
    assert snapshot == {"iteration": 100}
    assert client.get(f"/api/runs/{run_id}/mesh").json() == {"patches": None}

    assert client.post(f"/api/runs/{run_id}/stop").status_code == 200
    assert client.delete(f"/api/runs/{run_id}").status_code == 204
    assert client.fake.stopped == [run_id, run_id]
    assert client.get(f"/api/runs/{run_id}").status_code == 404


def test_rooms_list_scenarios_and_files(client):
    rooms = {r["room"]["id"]: r for r in client.get("/api/rooms").json()}
    office = rooms["office-level-6"]
    assert office["file"] == "office-level-6.yaml"
    assert office["source"].startswith("# yaml-language-server")
    names = [s["name"] for s in office["scenarios"]]
    assert names == ["reduced-supply", "no-fans", "peak", "light-clothing"]
    assert office["scenarios"][0]["scenario"]["supply_flow_m3_h"] == 1800
    assert office["warnings"] == []
    assert "templates" not in {r["file"] for r in rooms.values()}


def test_resolve_returns_room_estimate_and_positioned_problems(client):
    text = "extends: templates/open-office.yaml\nid: x\nname: X\nvars: {width: 15}\n"
    body = client.post("/api/rooms/resolve", content=text).json()
    assert body["ok"]
    assert body["room"]["footprint"][1] == [15, 0]
    assert len(body["room"]["supplies"]) == 12
    assert 15 < body["estimate"]["room_c"] < 30
    bad = client.post(
        "/api/rooms/resolve", content=text + "obstacles: {remove: [Nope]}\n"
    ).json()
    assert not bad["ok"]
    (problem,) = bad["problems"]
    assert (problem["line"], problem["file"]) == (5, None)
    assert "Nope" in problem["msg"]


def test_save_writes_only_plain_names_in_the_library(client, tmp_path, monkeypatch):
    from simulation import rooms as rooms_module

    library = tmp_path / "library"
    (library / "templates").mkdir(parents=True)
    for path in rooms_module.ROOMS_DIR.glob("templates/*.yaml"):
        (library / "templates" / path.name).write_text(path.read_text())
    monkeypatch.setattr(rooms_module, "ROOMS_DIR", library)
    text = "extends: templates/open-office.yaml\nid: level-9\nname: Level 9\n"
    for name in ("../evil.yaml", "a/b.yaml", "x.json", "Level9.yaml", ".hidden.yaml"):
        response = client.post("/api/rooms/save", params={"name": name}, content=text)
        assert response.status_code == 422, name
    saved = client.post(
        "/api/rooms/save", params={"name": "level-9.yaml"}, content=text
    )
    assert saved.status_code == 200
    assert (library / "level-9.yaml").read_text() == text
    clash = client.post("/api/rooms/save", params={"name": "other.yaml"}, content=text)
    assert clash.status_code == 409
    invalid = client.post(
        "/api/rooms/save", params={"name": "bad.yaml"}, content="id: x\n"
    )
    assert invalid.status_code == 422
    assert not (library / "bad.yaml").exists()


def test_room_source_text(client):
    text = client.get("/api/rooms/office-level-7-east/source").text
    assert text.startswith("# yaml-language-server")
    assert "extends: templates/open-office.yaml" in text
    assert client.get("/api/rooms/nope/source").status_code == 404


def test_run_keeps_scenario_name_and_source(client, office):
    body = {**office, "scenario_name": "no-fans", "source_yaml": "id: office\n"}
    status = client.post("/api/runs", json=body).json()
    assert status["scenario_name"] == "no-fans"
    folder = run_folder(status["id"])
    assert (folder / "source.yaml").read_text() == "id: office\n"
    assert "source_yaml" not in json.loads((folder / "request.json").read_text())
    assert client.get(f"/api/runs/{status['id']}").json()["request"][
        "scenario_name"
    ] == ("no-fans")


def test_edit_room_round_trip(client):
    text = client.get("/api/rooms/office-level-6/source").text
    body = client.post(
        "/api/rooms/edit",
        json={
            "text": text,
            "ops": [
                {
                    "op": "move",
                    "list": "fans",
                    "name": "Bladeless fan 1",
                    "centre": [3.5, 2.4, 2.7],
                },
                {
                    "op": "add",
                    "list": "returns",
                    "item": {"centre": [1, 7, 3], "size": [0.6, 0.6, 0]},
                },
            ],
        },
    ).json()
    assert body["ok"]
    assert body["added"] == ["Return"] or body["added"] == ["Return 2"]
    assert body["room"]["fans"][0]["centre"] == [3.5, 2.4, 2.7]
    assert "# Inputs from the Megagenix report" in body["text"]
    assert body["estimate"]["room_c"] > 0
    refused = client.post(
        "/api/rooms/edit",
        json={
            "text": text,
            "ops": [{"op": "remove", "list": "supplies", "name": "Ceiling diffuser"}],
        },
    ).json()
    assert not refused["ok"]
    assert "invalid" in refused["message"]


def test_volume_routes_serve_gzip_binary(client, office, tmp_path):
    from simulation.case.volume_file import Volume, write_volume

    status = client.post("/api/runs", json=office).json()
    folder = run_folder(status["id"])
    (folder / "snapshots").mkdir()
    volume = Volume(
        x=np.array([0, 1.0]),
        y=np.array([0, 1.0]),
        z=np.array([0, 1.0]),
        temperature_c=np.array([22.0]),
        velocity=np.zeros((1, 3)),
        iteration=50,
    )
    write_volume(folder / "snapshots/50.vol.bin.gz", volume)
    (folder / "snapshots/volumes.json").write_text("[50]")
    write_volume(folder / "volume.bin.gz", volume)
    assert client.get(f"/api/runs/{status['id']}/volumes").json() == {
        "iterations": [50],
        "final": True,
    }
    for url in (
        f"/api/runs/{status['id']}/snapshots/50/volume",
        f"/api/runs/{status['id']}/volume",
    ):
        response = client.get(url)
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/octet-stream"
        assert response.content[:4] == b"HCSV"  # the client undid the gzip
    assert (
        client.get(f"/api/runs/{status['id']}/snapshots/99/volume").status_code == 404
    )


def test_import_dxf_plan(client):
    from pathlib import Path

    plan = Path(main.__file__).parent / "rooms" / "plans" / "sample-office.dxf"
    response = client.post(
        "/api/rooms/import-dxf",
        params={"height_m": 3, "name": "Plan office"},
        content=plan.read_bytes(),
    )
    assert response.status_code == 200
    text = response.json()["text"]
    assert "id: plan-office" in text
    assert client.post("/api/rooms/check", content=text).status_code == 200
    bad = client.post("/api/rooms/import-dxf", params={"height_m": 3}, content=b"nope")
    assert bad.status_code == 422


def test_terminal_routes(client):
    listed = client.get("/api/terminals").json()
    assert [t["id"] for t in listed] == ["demo-terminal", "multi-storey-terminal"]
    layout = client.get("/api/terminals/demo-terminal").json()
    assert len(layout["spaces"]) == 14
    assert layout["network"]["converged"]
    hall = next(s for s in layout["spaces"] if s["id"] == "departure-hall")
    assert hall["occupied_top_m"] == 5
    concourse = next(s for s in layout["spaces"] if s["id"] == "concourse")
    assert concourse["footprint"][0] == [290, 20]
    assert client.get("/terminal").status_code == 200
    stacked = client.get("/api/terminals/multi-storey-terminal").json()
    assert stacked["network"]["converged"]
    floors = sorted({s["origin"][2] for s in stacked["spaces"]})
    assert floors == [0, 6.5, 12]
    whole = client.get("/api/terminals/multi-storey-terminal/whole").json()
    assert whole["partitions"] == 5


def test_terminal_what_if_resolves_the_network(client):
    base = client.post("/api/terminals/demo-terminal/network", json={}).json()
    hot = client.post(
        "/api/terminals/demo-terminal/network",
        json={"scenario": "hot-afternoon", "adjust": {"outdoor_c": 38}},
    ).json()
    assert hot["outdoor_c"] == 38
    assert hot["total_load_w"] > base["total_load_w"]
    bad = client.post(
        "/api/terminals/demo-terminal/network",
        json={"adjust": {"open": {"nowhere": 0.5}}},
    )
    assert bad.status_code == 422
    assert "no such connection" in bad.json()["detail"]
    assert client.get("/api/terminals/nope").status_code == 404


def test_terminal_drill_queues_a_tagged_run(client):
    response = client.post(
        "/api/terminals/demo-terminal/spaces/security/drill", json={"mesh": "coarse"}
    )
    assert response.status_code == 202
    run_id = response.json()["id"]
    assert client.fake.submitted == [run_id]
    detail = client.get(f"/api/runs/{run_id}").json()
    tag = detail["request"]["terminal"]
    assert tag["terminal"] == "demo-terminal"
    assert tag["space"] == "security"
    openings = {o["name"]: o for o in detail["request"]["room"]["openings"]}
    assert openings["Hall"]["model"] == "O1"
    assert openings["Hall"]["outside_c"]
    missing = client.post("/api/terminals/demo-terminal/spaces/nowhere/drill", json={})
    assert missing.status_code == 404


def test_whole_terminal_routes(client):
    whole = client.get("/api/terminals/demo-terminal/whole").json()
    assert whole["grid_cells"] > whole["cells"] > 10_000_000
    assert whole["nodes"] >= 1
    assert "hpc7g.16xlarge" in whole["describe"]
    assert whole["partitions"] == 16
    text = client.get("/api/terminals/demo-terminal/whole.yaml")
    assert text.status_code == 200
    assert "id: demo-terminal-whole" in text.text
