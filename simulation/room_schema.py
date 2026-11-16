"""Write the room JSON Schema that editors use to check and complete room files.

Run `python -m simulation.room_schema` after changing `Room`; a test fails if the
checked-in schema is stale.
"""

import json
from pathlib import Path

from simulation.room import Room
from simulation.rooms import ROOMS_DIR

SCHEMA_FILE = ROOMS_DIR / "room.schema.json"


def room_schema() -> dict:
    """Return the JSON Schema of a room file."""
    return Room.model_json_schema()


def schema_text() -> str:
    """Return the schema as the text written to `rooms/room.schema.json`."""
    return json.dumps(room_schema(), indent=2, ensure_ascii=False) + "\n"


def write_schema(path: Path = SCHEMA_FILE) -> None:
    """Write the schema to `path`."""
    path.write_text(schema_text())


if __name__ == "__main__":
    write_schema()
