"""Read and write the room library: one YAML file per room in `rooms/`.

JSON room files still load (YAML reads JSON), so older files and uploads work.

From the command line:

    python -m simulation.rooms check rooms/x.yaml       # errors and warnings
    python -m simulation.rooms resolve rooms/x.yaml     # the resolved room as YAML
    python -m simulation.rooms render rooms/x.yaml -o x.png
"""

import argparse
import sys
from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.scalarstring import FoldedScalarString

from simulation.room import Room
from simulation.room_source import (
    ROOM_SUFFIXES,
    ROOMS_DIR,
    ResolvedRoom,
    RoomFileError,
    resolve_file,
    resolve_text,
)

SCHEMA_LINE = "# yaml-language-server: $schema=room.schema.json\n"


def room_files(folder: Path = ROOMS_DIR) -> list[Path]:
    """Return the room files in a folder (not the schema, templates or subfolders)."""
    return sorted(
        path
        for path in folder.iterdir()
        if path.is_file()
        and path.suffix in ROOM_SUFFIXES
        and not path.name.endswith(".schema.json")
    )


def list_resolved(folder: Path = ROOMS_DIR) -> list[ResolvedRoom]:
    """Return every library room resolved, with its scenarios, sorted by name."""
    resolved = (resolve_file(path, library=folder) for path in room_files(folder))
    return sorted(resolved, key=lambda r: r.room.name)


def list_library(folder: Path | None = None) -> list[tuple[Path, ResolvedRoom]]:
    """Return each library file with its resolved room, sorted by room name."""
    folder = folder or ROOMS_DIR
    pairs = [(path, resolve_file(path, library=folder)) for path in room_files(folder)]
    return sorted(pairs, key=lambda pair: pair[1].room.name)


def list_rooms(folder: Path = ROOMS_DIR) -> list[Room]:
    """Return every room in the library, sorted by name."""
    return [resolved.room for resolved in list_resolved(folder)]


def load_room(path: Path) -> Room:
    """Read, resolve and validate one room file.

    Raises:
        RoomFileError: The file isn't a valid room; the message names the file.
    """
    library = ROOMS_DIR if path.resolve().is_relative_to(ROOMS_DIR) else path.parent
    return resolve_file(path, library=library).room


def parse_room(text: str, source: str = "room") -> Room:
    """Resolve and validate a room from YAML or JSON text.

    Raises:
        RoomFileError: The text isn't a valid room; problems carry positions.
    """
    return resolve_text(text, source).room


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


def find_resolved(room_id: str, folder: Path = ROOMS_DIR) -> ResolvedRoom:
    """Return the library room with this id, resolved with its scenarios.

    Raises:
        KeyError: No room has this id.
    """
    for resolved in list_resolved(folder):
        if resolved.room.id == room_id:
            return resolved
    raise KeyError(room_id)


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


def main(argv: list[str] | None = None) -> int:
    """Run the `check`, `resolve` or `render` command; return the exit code."""
    parser = argparse.ArgumentParser(prog="python -m simulation.rooms")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("check", "print errors and warnings"),
        ("resolve", "print the resolved room (and scenarios) as YAML"),
        ("render", "draw a top view and an isometric view"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("path", type=Path)
        if name == "render":
            command.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        resolved = resolve_file(args.path, library=_library_for(args.path))
    except RoomFileError as error:
        for problem in error.problems:
            print(f"error: {_where(problem, args.path.name)}{problem['message']}")
        return 1
    if args.command == "check":
        from simulation.room_checks import check_room

        warnings = check_room(resolved.room)
        for warning in warnings:
            print(f"warning: {warning.message}")
        names = ", ".join(s.name for s in resolved.scenarios) or "none"
        print(
            f"ok: {resolved.room.name}, {len(warnings)} warning(s), scenarios: {names}"
        )
    elif args.command == "resolve":
        sys.stdout.write(room_yaml(resolved.room))
    else:
        from simulation.room_render import render_room

        render_room(resolved.room, args.output)
        print(f"wrote {args.output}")
    return 0


def _library_for(path: Path) -> Path:
    resolved = path.resolve()
    return ROOMS_DIR if resolved.is_relative_to(ROOMS_DIR) else resolved.parent


def _where(problem: dict[str, Any], default: str) -> str:
    if not problem.get("line"):
        return ""
    return f"{problem.get('file') or default}:{problem['line']}:{problem['column']}: "


if __name__ == "__main__":
    raise SystemExit(main())
