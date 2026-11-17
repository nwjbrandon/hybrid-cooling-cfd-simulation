"""OpenFOAM checks for part 05: an open door, and CO2 from people."""

import shutil

import pytest

from simulation.case.run_simulation import run_simulation
from simulation.room import Room
from simulation.runs import (
    RunRequest,
    create_run,
    read_status,
    read_summary,
    run_folder,
)

pytestmark = [
    pytest.mark.openfoam,
    pytest.mark.skipif(shutil.which("blockMesh") is None, reason="needs OpenFOAM"),
]

BOX = {
    "footprint": [[0, 0], [4, 0], [4, 3], [0, 3]],
    "height_m": 2.5,
    "supplies": [
        {
            "name": "Supply",
            "kind": "ceiling_4way",
            "centre": [2.5, 1.5, 2.5],
            "size": [0.5, 0.5, 0],
            "flow_m3_h": 360,
            "temperature_c": 18,
        }
    ],
    "returns": [{"name": "Return", "centre": [3.5, 2.5, 2.5], "size": [0.4, 0.4, 0]}],
    "people": [
        {"name": "People", "centre": [2, 2, 0.6], "size": [1.5, 1, 1.2], "count": 4}
    ],
    "outdoor_c": 30,
}


def _run(tmp_path, room: Room) -> dict:
    status = create_run(
        RunRequest(room=room, scenario=room.default_scenario(), mesh="coarse"), tmp_path
    )
    folder = run_folder(status.id, tmp_path)
    run_simulation(folder, cores=2)
    assert read_status(folder).state == "succeeded", read_status(folder).error
    return read_summary(folder)


def test_open_door_exchange_matches_the_formula(tmp_path):
    """Part 05: exchange within 20 % of (C_d / 3) W sqrt(g' H^3), neutral plane
    within 0.2 H of mid-height, and the energy check closes with the door's heat."""
    door = {
        "name": "Door",
        "centre": [1.5, 0, 1.0],
        "size": [0.9, 0, 2.0],
        "kind": "door_hinged",
    }
    room = Room.model_validate(
        {"id": "door-box", "name": "Door box", **BOX, "openings": [door]}
    )
    summary = _run(tmp_path, room)
    (opening,) = summary["openings"]
    assert opening["model"] == "O2"
    assert opening["exchange_m3_s"] == pytest.approx(
        opening["formula_exchange_m3_s"], rel=0.2
    )
    assert abs(opening["neutral_plane_m"] - 1.0) <= 0.2 * 2.0
    assert abs(opening["net_m3_s"]) < 0.01 * opening["exchange_m3_s"]
    assert opening["heat_w"] < 0  # warm outdoor air comes in
    assert abs(summary["energy"]["error_pct"]) <= 3


def test_co2_settles_at_source_over_outdoor_air(tmp_path):
    """Part 05: a sealed room's exhaust CO2 equals outdoor + G / Q within 5 %."""
    room = Room.model_validate({"id": "co2-box", "name": "CO2 box", **BOX})
    summary = _run(tmp_path, room)
    quality = summary["air_quality"]
    rise = quality["steady_state_co2_ppm"] - quality["outdoor_co2_ppm"]
    measured = quality["exhaust_co2_ppm"] - quality["outdoor_co2_ppm"]
    assert rise > 50
    assert measured == pytest.approx(rise, rel=0.05)
    assert quality["age_s"]["mean"] > 0
