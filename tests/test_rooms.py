import json
from pathlib import Path

import pytest

from simulation.rooms import (
    ROOMS_DIR,
    RoomFileError,
    find_room,
    find_room_file,
    list_rooms,
    load_room,
    parse_room,
    room_files,
    room_yaml,
)

OLD_JSON = Path(__file__).parent / "fixtures" / "rooms-json"


def test_library_rooms_are_valid_and_unique():
    rooms = list_rooms()
    assert len(rooms) >= 5
    assert len({r.id for r in rooms}) == len(rooms)


def test_library_is_yaml_and_skips_the_schema():
    names = [path.name for path in room_files()]
    assert names
    assert all(name.endswith(".yaml") for name in names)
    assert "room.schema.json" not in names


# Deliberate changes since the JSON files, by change number.
CHANGED_SINCE_JSON = {"office-level-6": {"clo": 0.7}}  # C36: Singapore office attire
# C17: the office's fans became calibrated bladeless fans (kind and speeds added).
FAN_MODEL_ADDED = {"office-level-6", "l-shaped-lounge", "gate-holdroom"}
# C27: the holdroom gained its aerobridge door (closed unless boarding).
OPENINGS_ADDED = {"gate-holdroom"}


@pytest.mark.parametrize("old", sorted(OLD_JSON.glob("*.json")), ids=lambda p: p.stem)
def test_each_yaml_room_equals_its_old_json(old):
    expected = load_room(old).model_copy(update=CHANGED_SINCE_JSON.get(old.stem, {}))
    room = load_room(ROOMS_DIR / f"{old.stem}.yaml")
    if old.stem in FAN_MODEL_ADDED:
        fields = ("name", "centre", "diameter_m", "flow_m3_h", "direction", "power_w")
        assert [f.model_dump(include=set(fields)) for f in room.fans] == [
            f.model_dump(include=set(fields)) for f in expected.fans
        ]
        assert all(f.kind in ("bladeless", "hvls") for f in room.fans)
        room = room.model_copy(update={"fans": expected.fans})
    if old.stem in OPENINGS_ADDED:
        assert all(o.state == "closed" for o in room.openings)
        room = room.model_copy(update={"openings": []})
    assert room == expected


def test_find_room():
    assert find_room("office-level-6").name.startswith("Office")
    assert find_room_file("office-level-6").name == "office-level-6.yaml"
    with pytest.raises(KeyError):
        find_room("nope")


def test_load_room_names_the_bad_file(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text(json.dumps({"id": "x"}))
    with pytest.raises(ValueError, match=r"broken\.json"):
        load_room(path)


@pytest.mark.parametrize("suffix", [".yaml", ".yml", ".json"])
def test_all_suffixes_load(tmp_path, suffix, box_room):
    path = tmp_path / f"box{suffix}"
    text = box_room.model_dump_json() if suffix == ".json" else room_yaml(box_room)
    path.write_text(text)
    assert load_room(path) == box_room
    assert [p.name for p in room_files(tmp_path)] == [path.name]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("a: &x 1\nb: *x\n", "anchors"),
        ("id: !!python/object/apply:os.system [ls]\n", "tag"),
    ],
)
def test_unsafe_files_are_refused_with_the_name(tmp_path, text, message):
    path = tmp_path / "evil.yaml"
    path.write_text(text)
    with pytest.raises(RoomFileError, match=rf"evil\.yaml.*{message}"):
        load_room(path)


def test_oversized_file_is_refused(tmp_path):
    path = tmp_path / "huge.yaml"
    path.write_text("# " + "x" * 1_000_001)
    with pytest.raises(RoomFileError, match=r"huge\.yaml: file is over 1 MB"):
        load_room(path)


def test_validation_errors_carry_line_and_column(box_room):
    text = room_yaml(box_room).replace("flow_m3_h: 360", "flow_m3_h: -5")
    with pytest.raises(RoomFileError) as caught:
        parse_room(text, "box.yaml")
    (problem,) = caught.value.problems
    assert problem["path"] == ["supplies", 0, "flow_m3_h"]
    line = text.splitlines()[problem["line"] - 1]
    assert "flow_m3_h: -5" in line
    assert "line" in str(caught.value)


def test_room_yaml_round_trips_and_is_readable(box_room):
    text = room_yaml(box_room)
    assert text.startswith("# yaml-language-server: $schema=room.schema.json")
    assert "centre: [1, 1.5, 2.5]" in text
    assert parse_room(text) == box_room


def test_cli_check_resolve_and_render(tmp_path, capsys):
    from simulation.rooms import main

    path = ROOMS_DIR / "office-level-7-east.yaml"
    assert main(["check", str(path)]) == 0
    assert (
        "scenarios: no-fans, reduced-supply, peak, rearranged"
        in capsys.readouterr().out
    )
    assert main(["resolve", str(path)]) == 0
    resolved = parse_room(capsys.readouterr().out)
    assert len(resolved.supplies) == 12
    image = tmp_path / "room.png"
    assert main(["render", str(path), "-o", str(image)]) == 0
    assert image.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_cli_check_reports_positions(tmp_path, capsys):
    from simulation.rooms import main

    path = tmp_path / "bad.yaml"
    path.write_text("id: x\nname: X\nheight_m: 1\n")
    assert main(["check", str(path)]) == 1
    assert "error: bad.yaml:3:1: " in capsys.readouterr().out


def test_templates_resolve_and_stay_out_of_the_library():
    from simulation.room_source import resolve_file

    templates = sorted((ROOMS_DIR / "templates").glob("*.yaml"))
    assert {t.stem for t in templates} >= {"open-office", "meeting-room", "classroom"}
    for template in templates:
        assert resolve_file(template).room.id.startswith("template-")
    assert not any(r.id.startswith("template-") for r in list_rooms())


def test_office_floor_has_two_systems_and_an_uneven_split():
    from simulation.loads import resolve_loads

    room = find_room("office-floor")
    loads = resolve_loads(room, room.default_scenario())
    assert set(loads.ducts["systems"]) == {"AHU West", "AHU East"}
    shares = [t["share"] for t in loads.ducts["terminals"].values()]
    assert min(shares) < 0.8 < 1.2 < max(shares)
    assert sum(1 for o in room.obstacles if o.polygon) == 9  # the core and 8 columns
