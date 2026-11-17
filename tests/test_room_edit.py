import re
import textwrap

import pytest

from simulation.room_edit import EditError, apply_edits
from simulation.room_source import ROOMS_DIR, resolve_text

ROOM = textwrap.dedent(
    """\
    # A test room. This comment must survive every edit.
    id: test
    name: Test
    vars: {w: 8}
    footprint: [[0, 0], ["${w}", 0], ["${w}", 6], [0, 6]]
    height_m: 3  # floor to ceiling
    supplies:
      - {name: Diffuser A, centre: [2, 3, 3], size: [0.6, 0.6, 0], flow_m3_h: 400}
      - pattern: {grid: [2, 1], spacing: [2, 1], origin: ["${w / 2}", 3, 3]}
        item: {name: Slot, size: [0.6, 0.6, 0], flow_m3_h: 300}  # pattern comment
    returns:
      - {name: Return, centre: [7, 5, 3], size: [0.6, 0.6, 0]}
    """
)


def edit(text, *ops):
    new_text, resolved, added = apply_edits(text, list(ops))
    return new_text, resolved.room, added


def test_move_a_written_item_keeps_comments():
    text, room, _ = edit(
        ROOM,
        {"op": "move", "list": "supplies", "name": "Diffuser A", "centre": [1, 1, 3]},
    )
    assert room.supplies[0].centre == (1, 1, 3)
    assert "# A test room. This comment must survive every edit." in text
    assert "# floor to ceiling" in text
    assert "# pattern comment" in text
    assert "{name: Diffuser A, centre: [1, 1, 3]," in text


def test_moving_a_pattern_copy_moves_the_pattern_and_keeps_expressions():
    text, room, _ = edit(
        ROOM,
        {"op": "move", "list": "supplies", "name": "Slot 2-1", "centre": [6.5, 2, 3]},
    )
    assert [s.centre for s in room.supplies[1:]] == [(4.5, 2, 3), (6.5, 2, 3)]
    assert 'origin: ["${w / 2 + 0.5}", 2, 3]' in text


def test_updating_a_pattern_copy_changes_every_copy():
    _, room, _ = edit(
        ROOM,
        {
            "op": "update",
            "list": "supplies",
            "name": "Slot 1-1",
            "changes": {"flow_m3_h": 350},
        },
    )
    assert [s.flow_m3_h for s in room.supplies] == [400, 350, 350]


def test_removing_one_pattern_copy_writes_the_others_out():
    text, room, _ = edit(ROOM, {"op": "remove", "list": "supplies", "name": "Slot 1-1"})
    assert [s.name for s in room.supplies] == ["Diffuser A", "Slot 2-1"]
    assert room.supplies[1].centre == (6, 3, 3)
    assert "pattern:" not in text
    assert "# A test room." in text


def test_add_names_uniquely_and_flow_style():
    item = {"name": "Return", "centre": [1, 5, 3], "size": [0.6, 0.6, 0]}
    text, room, added = edit(ROOM, {"op": "add", "list": "returns", "item": item})
    assert added == ["Return 2"]
    assert [r.name for r in room.returns] == ["Return", "Return 2"]
    assert "- {name: Return 2, centre: [1, 5, 3], size: [0.6, 0.6, 0]}" in text
    _, room, _ = edit(
        text,
        {
            "op": "add",
            "list": "fans",
            "item": {"centre": [4, 3, 2.7], "diameter_m": 1.2, "flow_m3_h": 5000},
        },
    )
    assert room.fans[0].name == "Fan"


def test_footprint_and_top_level_fields():
    text, room, _ = edit(
        ROOM,
        {"op": "footprint", "points": [[0, 0], [9.04, 0], [9.04, 7], [0, 7]]},
        {"op": "set", "key": "height_m", "value": 3.2},
        {"op": "set", "key": "name", "value": "Renamed"},
    )
    assert room.footprint[1] == (9.04, 0)
    assert room.height_m == 3.2
    assert room.name == "Renamed"
    assert re.search(r"height_m: 3\.2 +# floor to ceiling", text)


def test_repeat_turns_an_item_into_a_pattern():
    text, room, _ = edit(
        ROOM,
        {
            "op": "repeat",
            "list": "supplies",
            "name": "Diffuser A",
            "pattern": {"line": 3, "spacing": 1.5, "direction": [0, 1, 0]},
        },
    )
    names = [s.name for s in room.supplies]
    assert names[:3] == ["Diffuser A 1", "Diffuser A 2", "Diffuser A 3"]
    assert room.supplies[2].centre == (2, 6, 3) or room.supplies[2].centre[1] == 6
    assert "pattern: {line: 3, spacing: 1.5" in text


def test_template_items_get_set_remove_and_add():
    child = textwrap.dedent(
        """\
        extends: templates/open-office.yaml  # keep me
        id: child
        name: Child
        """
    )
    text, room, _ = edit(
        child,
        {"op": "move", "list": "supplies", "name": "Diffuser 1-1", "centre": [1, 1, 3]},
        {"op": "remove", "list": "obstacles", "name": "Desk cluster 2-1"},
        {
            "op": "add",
            "list": "returns",
            "item": {"centre": [6, 0.3, 3], "size": [0.6, 0.6, 0]},
        },
    )
    assert "# keep me" in text
    assert "Diffuser 1-1: {centre: [1, 1, 3]}" in text
    assert "remove: [Desk cluster 2-1]" in text
    assert room.supplies[0].centre == (1, 1, 3)
    assert "Desk cluster 2-1" not in [o.name for o in room.obstacles]
    assert len(room.returns) == 3
    assert resolve_text(text).room == room


@pytest.mark.parametrize(
    ("op", "message"),
    [
        (
            {"op": "move", "list": "supplies", "name": "Nope", "centre": [1, 1, 3]},
            "no supplies",
        ),
        ({"op": "set", "key": "supplies", "value": []}, "can't set"),
        ({"op": "remove", "list": "returns", "name": "Return"}, "invalid"),
        (
            {"op": "move", "list": "supplies", "name": "Diffuser A", "centre": [1, 1]},
            "x, y and z",
        ),
        ({"op": "zap", "list": "supplies", "name": "Diffuser A"}, "unknown change"),
        (
            {
                "op": "repeat",
                "list": "supplies",
                "name": "Slot 1-1",
                "pattern": {"line": 2},
            },
            "only an item",
        ),
    ],
)
def test_bad_edits_are_refused(op, message):
    with pytest.raises(EditError, match=message):
        apply_edits(ROOM, [op])


def test_a_broken_file_must_be_fixed_first():
    with pytest.raises(EditError, match="fix them first"):
        apply_edits("id: x\n", [{"op": "set", "key": "name", "value": "y"}])


@pytest.mark.parametrize("path", sorted(ROOMS_DIR.glob("*.yaml")), ids=lambda p: p.name)
def test_library_files_survive_a_no_op_edit(path):
    text = path.read_text()
    name = resolve_text(text, folder=path.parent).room.name
    new_text, _, _ = apply_edits(
        text, [{"op": "set", "key": "name", "value": name}], folder=path.parent
    )
    assert new_text == text


def test_add_a_door_and_close_it():
    text = (ROOMS_DIR / "meeting-room.yaml").read_text()
    door = {"name": "Door", "centre": [3, 0, 1.05], "size": [0.9, 0, 2.1]}
    text, resolved, added = apply_edits(
        text, [{"op": "add", "list": "openings", "item": door}]
    )
    assert added == ["Door"]
    assert resolved.room.openings[0].state == "open"
    change = {"state": "closed"}
    op = {"op": "update", "list": "openings", "name": "Door", "changes": change}
    text, resolved, _ = apply_edits(text, [op])
    assert resolved.room.openings[0].state == "closed"
    assert "state: closed" in text


def test_moving_a_polygon_obstacle_shifts_its_outline():
    room_text = ROOM + textwrap.dedent(
        """\
        obstacles:
          - {name: Island, polygon: [[3, 2], [5, 2], [4, 4]], z_m: [0, 1]}
        """
    )
    text, room, _ = edit(
        room_text,
        {"op": "move", "list": "obstacles", "name": "Island", "centre": [5, 3, 0.5]},
    )
    assert room.obstacles[0].polygon == [(4, 2), (6, 2), (5, 4)]
    assert room.obstacles[0].centre == (5, 3, 0.5)
    assert "polygon: [[4, 2], [6, 2], [5, 4]]" in text
