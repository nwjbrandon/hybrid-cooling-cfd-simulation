"""Read and write the room library: one YAML file per room in `rooms/`.

JSON room files still load (YAML reads JSON), so older files and uploads work.
"""

from io import StringIO
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.scalarstring import FoldedScalarString

from simulation.room import Room
from simulation.room_text import RoomTextError, parse_text, position, to_plain

ROOMS_DIR = Path(__file__).resolve().parent.parent / "rooms"
ROOM_SUFFIXES = (".yaml", ".yml", ".json")
SCHEMA_LINE = "# yaml-language-server: $schema=room.schema.json\n"


class RoomFileError(ValueError):
    """A room file that isn't a valid room, with each problem and where it is."""

    def __init__(self, source: str, problems: list[dict[str, Any]]):
        """Keep the problems; each has `message`, `path`, `line` and `column`."""
        self.source = source
        self.problems = problems
        lines = [
            f"{p['message']}"
            + (f" at {'.'.join(map(str, p['path']))}" if p["path"] else "")
            + (f" (line {p['line']}, column {p['column']})" if p["line"] else "")
            for p in problems
        ]
        super().__init__(f"{source}: " + "; ".join(lines))


def room_files(folder: Path = ROOMS_DIR) -> list[Path]:
    """Return the room files in a folder (not the schema or subfolders)."""
    return sorted(
        path
        for path in folder.iterdir()
        if path.is_file()
        and path.suffix in ROOM_SUFFIXES
        and not path.name.endswith(".schema.json")
    )


def list_rooms(folder: Path = ROOMS_DIR) -> list[Room]:
    """Return every room in the library, sorted by name."""
    return sorted(
        (load_room(path) for path in room_files(folder)), key=lambda r: r.name
    )


def load_room(path: Path) -> Room:
    """Read and validate one room file.

    Raises:
        RoomFileError: The file isn't a valid room; the message names the file.
    """
    if path.stat().st_size > 1_000_000:
        raise RoomFileError(path.name, [_problem("file is over 1 MB")])
    return parse_room(path.read_text(), path.name)


def parse_room(text: str, source: str = "room") -> Room:
    """Parse and validate a room from YAML or JSON text.

    Raises:
        RoomFileError: The text isn't a valid room; problems carry positions.
    """
    try:
        tree = parse_text(text)
    except RoomTextError as error:
        raise RoomFileError(
            source, [_problem(error.message, line=error.line, column=error.column)]
        ) from error
    try:
        return Room.model_validate(to_plain(tree))
    except ValidationError as error:
        problems = []
        for detail in error.errors():
            path = [step for step in detail["loc"] if isinstance(step, str | int)]
            where = position(tree, path)
            problems.append(
                _problem(
                    detail["msg"],
                    path=path,
                    line=where[0] if where else None,
                    column=where[1] if where else None,
                )
            )
        raise RoomFileError(source, problems) from error


def _problem(
    message: str,
    path: list[str | int] | None = None,
    line: int | None = None,
    column: int | None = None,
) -> dict[str, Any]:
    return {"message": message, "path": path or [], "line": line, "column": column}


def room_yaml(room: Room) -> str:
    """Return a room as YAML, with coordinates written on one line each."""
    data = room.model_dump(mode="json", exclude_defaults=True)
    yaml = YAML(typ="rt", pure=True)
    yaml.width = 100
    yaml.indent(mapping=2, sequence=4, offset=2)
    out = StringIO()
    yaml.dump(_flow_numbers(data), out)
    return SCHEMA_LINE + out.getvalue()


def _tidy_number(value: Any) -> Any:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _flow_numbers(node: Any) -> Any:
    """Make lists of numbers (and lists of points) flow style: `[1, 2, 3]`."""
    if isinstance(node, dict):
        mapping = CommentedMap()
        for key, value in node.items():
            if key == "description" and isinstance(value, str) and len(value) > 60:
                mapping[key] = FoldedScalarString(value)
            else:
                mapping[key] = _flow_numbers(value)
        return mapping
    if isinstance(node, list):
        seq = CommentedSeq(_flow_numbers(value) for value in node)
        if all(_is_numeric(value) for value in node):
            seq.fa.set_flow_style()
        return seq
    return _tidy_number(node)


def _is_numeric(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int | float):
        return True
    return isinstance(value, list) and all(_is_numeric(v) for v in value)


def find_room(room_id: str, folder: Path = ROOMS_DIR) -> Room:
    """Return the library room with this id.

    Raises:
        KeyError: No room has this id.
    """
    for room in list_rooms(folder):
        if room.id == room_id:
            return room
    raise KeyError(room_id)


def find_room_file(room_id: str, folder: Path = ROOMS_DIR) -> Path:
    """Return the file of the library room with this id.

    Raises:
        KeyError: No room has this id.
    """
    for path in room_files(folder):
        if load_room(path).id == room_id:
            return path
    raise KeyError(room_id)
