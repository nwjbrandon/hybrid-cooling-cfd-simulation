import json

import pytest

from simulation.room_schema import SCHEMA_FILE, room_schema, schema_text, write_schema
from simulation.room_source import ROOMS_DIR
from simulation.room_text import parse_text, to_plain

jsonschema = pytest.importorskip("jsonschema")


def test_checked_in_schema_is_current():
    assert SCHEMA_FILE.read_text() == schema_text(), (
        "Run `uv run python -m simulation.room_schema` to update rooms/room.schema.json"
    )


def test_write_schema(tmp_path):
    path = tmp_path / "room.schema.json"
    write_schema(path)
    assert json.loads(path.read_text()) == room_schema()


@pytest.mark.parametrize(
    "path",
    sorted([*ROOMS_DIR.glob("*.yaml"), *ROOMS_DIR.glob("templates/*.yaml")]),
    ids=lambda p: p.name,
)
def test_every_library_file_matches_the_schema(path):
    jsonschema.validate(to_plain(parse_text(path.read_text())), room_schema())


def test_schema_catches_mistakes():
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"height_m": "tall"}, room_schema())
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"scenarios": {"x": {"fans_onn": 1}}}, room_schema())
