"""Read the room library: one JSON file per room in `rooms/`."""

import json
from pathlib import Path

from simulation.room import Room

ROOMS_DIR = Path(__file__).resolve().parent.parent / "rooms"


def list_rooms(folder: Path = ROOMS_DIR) -> list[Room]:
    """Return every room in the library, sorted by name."""
    return sorted(
        (load_room(path) for path in folder.glob("*.json")), key=lambda r: r.name
    )


def load_room(path: Path) -> Room:
    """Read and validate one room file.

    Raises:
        ValueError: The file isn't a valid room; the message names the file.
    """
    try:
        return Room.model_validate(json.loads(path.read_text()))
    except ValueError as error:
        raise ValueError(f"{path.name}: {error}") from error


def find_room(room_id: str, folder: Path = ROOMS_DIR) -> Room:
    """Return the library room with this id.

    Raises:
        KeyError: No room has this id.
    """
    for room in list_rooms(folder):
        if room.id == room_id:
            return room
    raise KeyError(room_id)
