import json
from pathlib import Path

import pytest

from simulation.runs import RunRequest, create_run, finish_stages, run_folder
from simulation.terminal import TerminalError, load_terminal
from simulation.terminal_drill import (
    drill_request,
    drill_result,
    find_drills,
    flow_change,
    main,
)
from tests.test_terminal_network import room_text, two_rooms, write

DEMO = Path("rooms/terminals/demo-terminal.yaml")


def test_demo_terminal_loads_with_systems_and_scenarios():
    terminal = load_terminal(DEMO)
    assert len(terminal.rooms) == 14
    # The airside unit sets the gates' and pier's supply; unpaired outdoor
    # openings that are open (the concourse's east end) join as they are.
    assert terminal.scenarios["gate-1"].supply_c == 15
    names = {link.name for link in terminal.links}
    assert "concourse.East end" in names
    assert "gate-2.Aerobridge door" not in names  # closed in its room file
    assert "gate-1.Aerobridge door" in names  # gate 1 is boarding
    night = load_terminal(DEMO, "quiet-night")
    assert night.outdoor_c == 27
    assert night.scenarios["pier"].people == pytest.approx(
        terminal.scenarios["pier"].people * 0.2
    )
    shut = load_terminal(DEMO, "doors-shut")
    entrance = next(lk for lk in shut.links if lk.name == "departure-hall.Entrance 1")
    assert entrance.open_fraction == 0


def test_paired_openings_must_match_in_size_and_place(tmp_path):
    path = two_rooms(tmp_path)
    (tmp_path / "b.yaml").write_text(
        (tmp_path / "b.yaml")
        .read_text()
        .replace("size: [0, 1, 2]", "size: [0, 1.2, 2]")
    )
    with pytest.raises(TerminalError, match=r"width 1 m against 1\.2 m"):
        load_terminal(path, library=tmp_path)
    (tmp_path / "b.yaml").write_text(
        (tmp_path / "b.yaml")
        .read_text()
        .replace("size: [0, 1.2, 2]", "size: [0, 1, 2]")
    )
    path.write_text(
        path.read_text().replace("origin: [10, 0, 0]", "origin: [12, 0, 0]")
    )
    with pytest.raises(TerminalError, match=r"2\.0 m from b\.Door"):
        load_terminal(path, library=tmp_path)


def test_every_problem_is_reported(tmp_path):
    write(
        tmp_path,
        "a.yaml",
        room_text(
            "a",
            openings=(
                "openings:\n  - {name: Door, kind: open_side, centre: [10, 5, 1], "
                "size: [0, 1, 2], connects_to: b}"
            ),
        ),
    )
    path = write(
        tmp_path,
        "t.yaml",
        """
id: bad
name: Bad
spaces:
  - {id: a, room: a.yaml}
  - {id: c, room: missing.yaml}
connections:
  - {from: a.Window, to: outdoors}
systems:
  - {id: ahu, supply_c: 15, serves: [a, z]}
scenarios:
  odd: {open: {a.Nothing: 0.5}}
""",
    )
    with pytest.raises(TerminalError) as caught:
        load_terminal(path, library=tmp_path)
    text = str(caught.value)
    assert "space c:" in text
    assert "a has no opening named Window" in text
    assert "serves z: no such space" in text
    assert "a.Door connects to b but isn't paired" in text
    with pytest.raises(TerminalError, match="no terminal scenario named nope"):
        load_terminal(path, "nope", library=tmp_path)


def test_drill_room_takes_the_neighbours_air(tmp_path):
    terminal = load_terminal(two_rooms(tmp_path), library=tmp_path)
    request, result = drill_request(terminal, "a", mesh="coarse")
    door = request.room.openings[0]
    assert door.model == "O1"
    assert door.outside_c == pytest.approx(result.space("b").mixed_c, abs=0.01)
    assert door.outside_co2_ppm is not None
    # Equal pressures at the floor less the two columns' weight: tiny but set.
    assert abs(door.outside_pressure_pa) < 1
    assert request.terminal.space == "a"
    assert request.terminal.network_flows["Door"] > 0


def test_a_part_open_connection_is_narrowed():
    terminal = load_terminal(DEMO)
    request, _ = drill_request(terminal, "departure-hall", mesh="facility")
    entrance = next(o for o in request.room.openings if o.name == "Entrance 1")
    assert entrance.size[0] == pytest.approx(0.9)
    assert entrance.outside_c is None  # outdoors stays outdoors
    check_in = next(o for o in request.room.openings if o.name == "Check-in")
    assert check_in.outside_c is not None
    assert check_in.model == "O1"


def test_finished_drill_runs_feed_the_network(tmp_path):
    terminal = load_terminal(two_rooms(tmp_path), library=tmp_path)
    request, _ = drill_request(terminal, "a", mesh="coarse")
    runs = tmp_path / "runs"
    status = create_run(request, runs_dir=runs)
    folder = run_folder(status.id, runs)
    summary = {
        "estimate": {"supply_c": 14.0},
        "exhaust_c": 20.0,
        "occupied": {"air_c": {"mean": 18.5}},
        "air_quality": {
            "outdoor_co2_ppm": 420,
            "exhaust_co2_ppm": 620,
            "co2_ppm": {"mean": 570},
        },
        "openings": [{"name": "Door", "inside_c": 19.0, "exchange_m3_s": 0.4}],
    }
    (folder / "summary.json").write_text(json.dumps(summary))
    finish_stages(folder, state="succeeded", stage="Done")
    drill = drill_result(folder)
    assert drill.occupied_share == pytest.approx(0.75)
    assert drill.co2_share == pytest.approx(0.75)
    assert drill.side_k == {"Door": -1.0}
    assert drill.roof_rise_k is None
    found = find_drills("two", None, runs)
    assert set(found) == {"a"}
    assert find_drills("two", "other", runs) == {}
    assert find_drills("elsewhere", None, runs) == {}


def test_flow_change():
    assert flow_change({"A": 1.0, "B": 2.0}, {"A": 1.02, "B": 1.8}) == pytest.approx(
        0.1
    )
    assert flow_change({}, {"A": 1.0}) == 0.0


def test_network_command_prints_every_space(capsys):
    assert main(["network", str(DEMO)]) == 0
    out = capsys.readouterr().out
    assert "departure-hall" in out
    assert "converged" in out
    assert main(["network", str(DEMO), "--scenario", "quiet-night", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["outdoor_c"] == 27
    assert len(data["spaces"]) == 14


def test_run_request_keeps_the_terminal_tag(tmp_path):
    terminal = load_terminal(two_rooms(tmp_path), library=tmp_path)
    request, _ = drill_request(terminal, "b", mesh="coarse")
    again = RunRequest.model_validate_json(request.model_dump_json())
    assert again.terminal == request.terminal
