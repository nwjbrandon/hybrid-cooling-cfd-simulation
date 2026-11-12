import json

import pytest

from simulation.rooms import find_room, list_rooms, load_room


def test_library_rooms_are_valid_and_unique():
    rooms = list_rooms()
    assert len(rooms) >= 5
    assert len({r.id for r in rooms}) == len(rooms)


def test_find_room():
    assert find_room("office-level-6").name.startswith("Office")
    with pytest.raises(KeyError):
        find_room("nope")


def test_load_room_names_the_bad_file(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text(json.dumps({"id": "x"}))
    with pytest.raises(ValueError, match=r"broken\.json"):
        load_room(path)
