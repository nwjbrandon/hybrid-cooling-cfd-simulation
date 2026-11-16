from simulation.room_schema import SCHEMA_FILE, room_schema, schema_text, write_schema


def test_checked_in_schema_is_current():
    assert SCHEMA_FILE.read_text() == schema_text(), (
        "Run `uv run python -m simulation.room_schema` to update rooms/room.schema.json"
    )


def test_schema_describes_a_room(tmp_path):
    schema = room_schema()
    assert {"id", "footprint", "supplies", "returns"} <= set(schema["required"])
    path = tmp_path / "room.schema.json"
    write_schema(path)
    assert path.read_text() == schema_text()
