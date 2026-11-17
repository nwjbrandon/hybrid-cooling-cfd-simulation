"""Write the room-file JSON Schema that editors use to check and complete room files.

The schema describes room files as written, not only the resolved `Room`: it
adds `extends`, `vars`, `scenario`, `scenarios`, `matrix` and `remove`; lets any number
be a `${...}` expression; lets any object list hold pattern items or be a map
of `add`/`remove`/`set` operations; and requires nothing at the top level,
because a file that extends a template may set only a few fields. Full
validation happens when the file is resolved.

Run `python -m simulation.room_schema` after changing `Room` or `Scenario`; a
test fails if the checked-in schema is stale.
"""

import copy
import json
from pathlib import Path
from typing import Any

from simulation.room import Room, Scenario
from simulation.room_source import LIST_KEYS, ROOMS_DIR

SCHEMA_FILE = ROOMS_DIR / "room.schema.json"
EXPRESSION = {"type": "string", "pattern": r"^\s*\$\{.*\}\s*$"}
PATTERN_ITEM = {
    "type": "object",
    "description": "Copies of `item` placed by a pattern (grid, line, rows, "
    "along_wall or fill)",
    "properties": {
        "pattern": {
            "type": "object",
            "properties": {
                "grid": {"type": "array", "items": {"type": "integer"}},
                "line": {"type": "integer"},
                "rows": {"type": "integer"},
                "along_wall": {"type": "integer"},
                "fill": {"type": "number"},
                "spacing": {},
                "origin": {"type": "array"},
                "direction": {"type": "array"},
                "seats_per_row": {"type": "integer"},
                "row_pitch": {"type": "number"},
                "seat_pitch": {"type": "number"},
                "aisle_after": {"type": "integer"},
                "aisle_width": {"type": "number"},
                "count": {"type": "integer"},
                "inset": {"type": "number"},
                "z": {"type": "number"},
                "area": {"type": "array"},
                "name": {"type": "string"},
            },
        },
        "item": {"type": "object"},
    },
    "required": ["pattern", "item"],
}


def room_schema() -> dict[str, Any]:
    """Return the JSON Schema of a room file as written."""
    schema = _allow_expressions(copy.deepcopy(Room.model_json_schema()))
    schema.pop("required", None)
    properties = schema["properties"]
    properties["components"] = {
        "type": "array",
        "description": "Groups from library/components, placed `at` [x, y] and "
        "turned by `rotate` (0, 90, 180, 270)",
        "items": {
            "type": "object",
            "properties": {
                "model": {"type": "string"},
                "name": {"type": "string"},
                "at": {"type": "array", "items": {"type": "number"}},
                "rotate": {"type": "number"},
            },
            "required": ["model"],
        },
    }
    for key in LIST_KEYS:
        listed = properties[key]
        items = listed.get("items", {})
        pattern_item = _allow_expressions(copy.deepcopy(PATTERN_ITEM))
        array = {**listed, "items": {"anyOf": [items, pattern_item]}}
        operations = {
            "type": "object",
            "description": "Change the template's list: add items, remove or "
            "set items by name",
            "properties": {
                "add": array,
                "remove": {"type": "array", "items": {"type": "string"}},
                "set": {"type": "object", "additionalProperties": {"type": "object"}},
            },
            "additionalProperties": False,
        }
        properties[key] = {"anyOf": [array, operations]}
    scenario = _allow_expressions(copy.deepcopy(Scenario.model_json_schema()))
    scenario.pop("required", None)
    scenario["additionalProperties"] = False
    named = copy.deepcopy(scenario)
    named["properties"]["room"] = {
        "type": "object",
        "description": "Changes to the room for this scenario, merged like `extends`",
    }
    properties.update(
        {
            "extends": {
                "type": "string",
                "description": "A room or template in the library to start from",
            },
            "vars": {
                "type": "object",
                "description": "Numbers used in ${...} expressions",
                "additionalProperties": {"anyOf": [{"type": "number"}, EXPRESSION]},
            },
            "remove": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Fields of the template to drop, such as `fans`",
            },
            "scenario": {
                **scenario,
                "description": "Overrides on the default scenario",
            },
            "scenarios": {
                "type": "object",
                "description": "Named scenarios: overrides on the default scenario",
                "additionalProperties": named,
            },
            "matrix": {
                "type": "object",
                "description": "Scenario inputs and their values: a named scenario "
                "for every combination",
                "additionalProperties": {"type": "array", "minItems": 1},
            },
        }
    )
    return schema


def _allow_expressions(node: Any) -> Any:
    """Let every number in a schema also be a `${...}` expression."""
    if isinstance(node, dict):
        if node.get("type") in ("number", "integer"):
            number = dict(node)
            description = number.pop("description", None)
            title = number.pop("title", None)
            default = number.pop("default", None)
            result: dict[str, Any] = {"anyOf": [number, EXPRESSION]}
            for key, value in (
                ("title", title),
                ("description", description),
                ("default", default),
            ):
                if value is not None:
                    result[key] = value
            return result
        return {key: _allow_expressions(value) for key, value in node.items()}
    if isinstance(node, list):
        return [_allow_expressions(value) for value in node]
    return node


def schema_text() -> str:
    """Return the schema as the text written to `rooms/room.schema.json`."""
    return json.dumps(room_schema(), indent=2, ensure_ascii=False) + "\n"


def write_schema(path: Path = SCHEMA_FILE) -> None:
    """Write the schema to `path`."""
    path.write_text(schema_text())


if __name__ == "__main__":
    write_schema()
