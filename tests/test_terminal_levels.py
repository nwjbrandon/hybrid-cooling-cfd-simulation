"""Spaces on several storeys (part 08): the checks, the network and the merged case."""

from pathlib import Path

import pytest

from simulation.terminal import TerminalError, load_terminal
from simulation.terminal_case import terminal_room
from simulation.terminal_levels import Stack, floor_levels, overlap_problems
from simulation.terminal_network import solve_network
from tests.test_terminal_network import room_text, write

LIBRARY = Path(__file__).resolve().parents[1] / "rooms"


def stacked_rooms(folder: Path, high_z: float = 3.5) -> Path:
    """A room over a room, and a stair well beside both, open to each."""
    low = (
        "openings:\n  - {name: Well, kind: open_side, centre: [10, 5, 1], "
        "size: [0, 2, 2], connects_to: well}\n"
        "external_walls:\n  - {edge: 0, window_fraction: 0.5, solar_w: 1000}"
    )
    high = (
        "openings:\n  - {name: Well, kind: open_side, centre: [10, 5, 1], "
        "size: [0, 2, 2], connects_to: well}\n"
        "external_walls:\n  - {edge: 0, u_value: 0.4}"
    )
    well = (
        "openings:\n"
        "  - {name: Low, kind: open_side, centre: [0, 5, 1], size: [0, 2, 2], "
        "connects_to: low}\n"
        f"  - {{name: High, kind: open_side, centre: [0, 5, {high_z + 1}], "
        "size: [0, 2, 2], connects_to: high}"
    )
    write(folder, "low.yaml", room_text("low", supply_c=14, openings=low))
    write(folder, "high.yaml", room_text("high", supply_c=18, openings=high))
    write(
        folder,
        "well.yaml",
        room_text(
            "well", width=5, height=high_z + 3, flow=300, watts=300, openings=well
        ),
    )
    return write(
        folder,
        "t.yaml",
        f"""
id: stacked
name: Stacked
spaces:
  - {{id: low, room: low.yaml}}
  - {{id: high, room: high.yaml, origin: [0, 0, {high_z}]}}
  - {{id: well, room: well.yaml, origin: [10, 0, 0]}}
connections:
  - {{from: low.Well, to: well.Low}}
  - {{from: high.Well, to: well.High}}
""",
    )


def test_spaces_may_not_overlap_or_touch_without_a_floor():
    low = Stack("low", [(0, 0), (10, 0), (10, 10), (0, 10)], 0, 3)
    over = Stack("over", [(5, 5), (15, 5), (15, 15), (5, 15)], 2, 5)
    touching = Stack("touching", [(0, 0), (10, 0), (10, 10), (0, 10)], 3.1, 6)
    beside = Stack("beside", [(10, 0), (20, 0), (20, 10), (10, 10)], 0, 3)
    above = Stack("above", [(0, 0), (10, 0), (10, 10), (0, 10)], 3.5, 6)
    assert "overlap" in overlap_problems([low, over])[0]
    assert "floor of at least" in overlap_problems([low, touching])[0]
    assert overlap_problems([low, beside, above]) == []
    assert floor_levels([low, beside, above]) == [0, 3.5]


def test_loading_reports_spaces_that_overlap(tmp_path):
    path = stacked_rooms(tmp_path, high_z=2.0)
    with pytest.raises(TerminalError, match="overlap"):
        load_terminal(path, library=tmp_path)


def test_network_solves_stacked_spaces(tmp_path):
    result = solve_network(load_terminal(stacked_rooms(tmp_path), library=tmp_path))
    assert result.converged
    links = {link.a: link for link in result.links}
    assert set(links) == {"low", "high"}
    # Each door's neutral plane is at its own floor's mid-door height.
    assert links["low"].neutral_plane_m == pytest.approx(1.0, abs=0.3)
    assert links["high"].neutral_plane_m == pytest.approx(4.5, abs=0.3)
    # The well is cooler than both rooms, so it cools each through its door.
    assert links["low"].heat_to_a_w < 0
    assert links["high"].heat_to_a_w < 0


def test_merged_case_puts_a_floor_between_storeys(tmp_path):
    room = terminal_room(load_terminal(stacked_rooms(tmp_path), library=tmp_path))
    assert room.height_m == pytest.approx(6.5)
    assert sorted(map(tuple, room.footprint)) == sorted(
        [(0, 0), (10, 0), (15, 0), (15, 10), (10, 10), (0, 10)]
    )
    solids = [o for o in room.obstacles if o.name.startswith("solid")]
    assert [(s.z_m, s.walkable) for s in solids] == [((3.0, 3.5), True)]
    assert solids[0].outline() == [(0, 0), (10, 0), (10, 10), (0, 10)]
    walls = {(p.name.split(" (")[0], p.z_m): len(p.gaps) for p in room.partitions}
    assert walls == {("low | well", (0.0, 3.0)): 1, ("high | well", (3.5, 6.5)): 1}
    regions = {r.name: r.z_m for r in room.regions}
    assert regions == {"low": (0, 3), "high": (3.5, 6.5), "well": (0, 6.5)}


def test_stacked_external_walls_keep_each_storeys_areas(tmp_path):
    room = terminal_room(load_terminal(stacked_rooms(tmp_path), library=tmp_path))
    south = next(w for w in room.external_walls if w.edge == 0)
    # Glazing: 0.5 of the low room's 3 m over the merged 6.5 m.
    assert south.window_fraction == pytest.approx(1.5 / 6.5)
    # Opaque conductance per metre: low 0.5 x 1.5 m (its default U) + high 0.4 x 3 m.
    assert south.u_value * (6.5 - 1.5) == pytest.approx(0.5 * 1.5 + 0.4 * 3)
    assert south.solar_w == pytest.approx(1000)


def test_stacked_spaces_need_straight_outlines(tmp_path):
    path = stacked_rooms(tmp_path)
    low = tmp_path / "low.yaml"
    low.write_text(
        low.read_text().replace(
            "[[0, 0], [10, 0], [10, 10], [0, 10]]",
            "[[0, 0], [10, 0], [10, 10], [1, 10]]",
        )
    )
    with pytest.raises(TerminalError, match="along x"):
        terminal_room(load_terminal(path, library=tmp_path))


def test_library_multi_storey_terminal():
    path = LIBRARY / "terminals" / "multi-storey-terminal.yaml"
    terminal = load_terminal(path)
    result = solve_network(terminal)
    assert result.converged
    room = terminal_room(terminal)
    assert room.height_m == pytest.approx(18)
    floors = sorted({s.z_m for s in room.obstacles if s.name.startswith("solid")})
    assert floors == [(6.0, 6.5), (11.5, 12.0)]
    assert len(room.partitions) == 5
    assert all(len(p.gaps) == 1 for p in room.partitions)
