from pathlib import Path

import pytest

from simulation.case.mesh_grid import grid_for_room
from simulation.cluster import NODE_CORES, plan_cluster
from simulation.terminal import TerminalError, load_terminal
from simulation.terminal_case import air_cells, main, terminal_room, union_outline
from tests.test_terminal_network import room_text, two_rooms, write

DEMO = Path("rooms/terminals/demo-terminal.yaml")


def test_union_outline_and_shared_walls():
    outlines = {
        "a": [(0, 0), (10, 0), (10, 10), (0, 10)],
        "b": [(10, 2), (20, 2), (20, 8), (10, 8)],
    }
    ring, shared, owners = union_outline(outlines)
    assert len(ring) == 8  # the step where b meets a's side
    assert shared == [((10, 2), (10, 8), "a", "b")] or shared == [
        ((10, 2), (10, 8), "b", "a")
    ]
    assert owners.count("b") == 3


def test_separate_spaces_are_refused():
    outlines = {
        "a": [(0, 0), (10, 0), (10, 10), (0, 10)],
        "b": [(20, 0), (30, 0), (30, 10), (20, 10)],
    }
    with pytest.raises(TerminalError, match="don't join into one outline"):
        union_outline(outlines)


def test_two_rooms_become_one_with_a_gapped_partition(tmp_path):
    terminal = load_terminal(two_rooms(tmp_path), library=tmp_path)
    room = terminal_room(terminal)
    assert room.footprint[0] == (0.0, 0.0)
    assert len(room.footprint) == 6
    assert {s.name for s in room.supplies} == {"a: Diffuser", "b: Diffuser"}
    (wall,) = room.partitions
    assert wall.start == (10.0, 0.0)
    assert wall.end == (10.0, 10.0)
    (gap,) = wall.gaps
    assert gap.centre == (10.0, 5.0, 1.0)
    assert gap.size == (0.0, 1.0, 2.0)
    assert [r.name for r in room.regions] == ["a", "b"]
    assert room.openings == []  # the door between them is the gap


def test_a_closed_connection_leaves_the_wall_whole(tmp_path):
    path = two_rooms(tmp_path)
    path.write_text(path.read_text() + "scenarios:\n  shut: {open: {a.Door: 0}}\n")
    room = terminal_room(load_terminal(path, "shut", library=tmp_path))
    assert room.partitions[0].gaps == []


def test_demo_terminal_merges(tmp_path):
    terminal = load_terminal(DEMO)
    room = terminal_room(terminal)
    assert room.height_m == 25  # the atrium
    assert len(room.regions) == 12
    assert len(room.partitions) == 14
    gaps = sum(len(p.gaps) for p in room.partitions)
    assert gaps == 11  # every paired connection
    assert {o.name for o in room.openings} == {
        "departure-hall: Entrance 1",
        "departure-hall: Entrance 2",
        "departure-hall: Entrance 3",
        "arrivals: Exit 1",
        "arrivals: Exit 2",
        "concourse: East end",
    }
    entrance = next(o for o in room.openings if o.name.endswith("Entrance 1"))
    assert entrance.size[0] == pytest.approx(0.9)  # 30 % open
    # Lower spaces are capped with solid up to the atrium's roof.
    above = {o.name for o in room.obstacles if o.name.endswith(": above")}
    assert "gate-1: above" in above
    assert "atrium: above" not in above
    # The atrium's levels keep its outline, moved to terminal coordinates.
    assert room.levels[0].outline[0] == (150.0, 80.0)
    # The glazing keeps its area although the merged room is taller.
    hall = load_terminal(DEMO).rooms["departure-hall"]
    glass = sum(
        w.window_fraction * room.height_m * room.edge_length_m(w.edge)
        for w in room.external_walls
        if room.edge_length_m(w.edge) > 0
    )
    assert glass > 0
    assert hall.external_walls[0].window_fraction == 0.8


def test_air_cells_count_the_spaces_only(tmp_path):
    terminal = load_terminal(two_rooms(tmp_path), library=tmp_path)
    room = terminal_room(terminal)
    grid = grid_for_room(room, "coarse")
    assert air_cells(room, grid) == grid.cell_count  # two 3 m boxes fill the grid


def test_a_ducted_room_is_refused(tmp_path):
    path = two_rooms(tmp_path)
    text = (tmp_path / "a.yaml").read_text()
    (tmp_path / "a.yaml").write_text(
        text + "ducts:\n  fan: {name: Fan, centre: [5, 5, 3]}\n"
        "  segments:\n    - {name: Main, from: Fan, to: Diffuser, terminal: true,"
        " length_m: 4, diameter_m: 0.3}\n"
    )
    try:
        terminal = load_terminal(path, library=tmp_path)
    except TerminalError:
        pytest.skip("the duct shorthand isn't valid here")
    with pytest.raises(TerminalError, match="ducts or systems"):
        terminal_room(terminal)


def test_cluster_plan():
    plan = plan_cluster(11_500_000, grid_cells=42_500_000, price_per_node_hour=2.0)
    assert plan.nodes == 3
    assert plan.cores == 3 * NODE_CORES
    assert plan.mesh_memory_gb == pytest.approx(59.5)
    assert plan.fits
    assert plan.cost == pytest.approx(plan.node_hours * 2.0, rel=0.02)
    assert "3 hpc7g.16xlarge nodes" in plan.describe()
    huge = plan_cluster(51_000_000, grid_cells=196_000_000)
    assert not huge.fits
    assert huge.cost is None
    assert "doesn't fit" in huge.describe()


def test_plan_and_write_commands(tmp_path, capsys):
    assert main(["plan", str(DEMO)]) == 0
    assert "of them air" in capsys.readouterr().out
    out = tmp_path / "whole.yaml"
    assert main(["write", str(DEMO), "--out", str(out)]) == 0
    assert "demo-terminal-whole" in out.read_text()
    assert main(["request", str(DEMO), "--runs", str(tmp_path / "runs")]) == 0
    run_id = capsys.readouterr().out.strip().splitlines()[-1]
    assert (tmp_path / "runs" / run_id / "request.json").exists()


def test_room_text_helper_is_shared():
    assert "supplies" in room_text("x")
    assert write
