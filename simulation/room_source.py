"""Resolve a room file into an ordinary `Room` and its named scenarios.

A room file can start from a template (`extends`), set `vars` used in
`${...}` expressions, place repeated objects with patterns, change a
template's lists by name (`add`, `remove`, `set`), and carry a default
`scenario` plus named `scenarios`. All of that is resolved here, so the
solver, the replay and saved runs only ever see a plain `Room`.

Merge rules, applied from the deepest template up:

- maps merge key by key; `null` deletes a key; a top-level `remove: [key, ...]`
  deletes whole keys (`remove: [fans]` drops a template's fans);
- a list is replaced, unless written as a map of operations:
  `{add: [items]}` appends, `{remove: [names]}` deletes items by name, and
  `{set: {name: {changes}}}` merges changes into an item by name. Operations
  apply after patterns expand, so expanded names (`Desk cluster 2-1`) work.

Every node remembers its file, line and column, so errors point at the line
that caused them, even inside a template.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from simulation.expressions import ExpressionError, substitute
from simulation.patterns import PatternError, expand
from simulation.room import Room, Scenario
from simulation.room_text import MAX_BYTES, RoomTextError, parse_text, to_plain

ROOMS_DIR = Path(__file__).resolve().parent.parent / "rooms"
ROOM_SUFFIXES = (".yaml", ".yml", ".json")
MAX_DEPTH = 5
LIST_KEYS = {
    "supplies": "Supply",
    "returns": "Return",
    "fans": "Fan",
    "obstacles": "Obstacle",
    "people": "People",
    "heat_sources": "Heat source",
    "openings": "Opening",
    "components": "Component",
    "levels": "Level",
    "systems": "System",
    "partitions": "Partition",
    "regions": "Region",
}
SOURCE_KEYS = {"extends", "vars", "scenario", "scenarios", "matrix", "remove"}
LIST_OPS = {"add", "remove", "set"}


@dataclass(frozen=True)
class Pos:
    """Where a node is: a file name (None for the text being edited), line, column."""

    file: str | None
    line: int
    column: int


class SrcDict(dict):
    """A dict that remembers where it and each of its keys came from."""

    def __init__(self, *args: Any, pos: Pos | None = None, **kwargs: Any):
        """Make the dict; `pos` is where it starts."""
        super().__init__(*args, **kwargs)
        self.pos = pos
        self.key_pos: dict[str, Pos] = {}
        self.from_pattern = False


class SrcList(list):
    """A list that remembers where it and each item came from.

    `ops` holds list operations (`add`, `remove`, `set`) still to apply.
    """

    def __init__(self, *args: Any, pos: Pos | None = None):
        """Make the list; `pos` is where it starts."""
        super().__init__(*args)
        self.pos = pos
        self.ops: list[tuple[dict[str, Any], Pos | None]] = []


class RoomFileError(ValueError):
    """A room file that isn't a valid room, with each problem and where it is."""

    def __init__(self, source: str, problems: list[dict[str, Any]]):
        """Keep the problems; each has `message`, `path`, `file`, `line`, `column`."""
        self.source = source
        self.problems = problems
        super().__init__(f"{source}: " + "; ".join(_describe(p) for p in problems))


def _describe(problem: dict[str, Any]) -> str:
    text = problem["message"]
    if problem["path"]:
        text += f" at {'.'.join(map(str, problem['path']))}"
    if problem["line"]:
        where = f"{problem['file']}, " if problem.get("file") else ""
        text += f" ({where}line {problem['line']}, column {problem['column']})"
    return text


def problem(
    message: str, pos: Pos | None = None, path: list[str | int] | None = None
) -> dict[str, Any]:
    """Return a problem record, as the API and the editor expect it."""
    return {
        "message": message,
        "path": path or [],
        "file": pos.file if pos else None,
        "line": pos.line if pos else None,
        "column": pos.column if pos else None,
    }


class _Fail(Exception):
    def __init__(self, message: str, pos: Pos | None, path: list | None = None):
        super().__init__(message)
        self.record = problem(message, pos, path)


@dataclass
class NamedScenario:
    """A scenario in the room file, and the room it runs on if it changes the room."""

    name: str
    scenario: Scenario
    room: Room | None = None


@dataclass(frozen=True)
class ItemSource:
    """Where a resolved object was written, and whether a pattern made it."""

    pos: Pos | None
    from_pattern: bool


@dataclass
class ResolvedRoom:
    """A room file resolved: the room, its default scenario and named scenarios.

    `sources` maps each object, by list and name, to where it was written, so
    an editor can change the right line: the item itself, the pattern that made
    it, or (for a template's item) a `set` in the file being edited.
    """

    room: Room
    scenario: Scenario
    scenarios: list[NamedScenario] = field(default_factory=list)
    document: dict[str, Any] = field(default_factory=dict)
    sources: dict[tuple[str, str], ItemSource] = field(default_factory=dict)

    def find_scenario(self, name: str) -> NamedScenario:
        """Return the named scenario.

        Raises:
            KeyError: The file has no scenario with this name.
        """
        for named in self.scenarios:
            if named.name == name:
                return named
        raise KeyError(name)


def resolve_file(path: Path, library: Path = ROOMS_DIR) -> ResolvedRoom:
    """Resolve a room file on disk.

    Raises:
        RoomFileError: The file isn't a valid room; the message names the file.
    """
    if path.stat().st_size > MAX_BYTES:
        raise RoomFileError(path.name, [problem("file is over 1 MB")])
    return resolve_text(
        path.read_text(),
        path.name,
        folder=path.parent,
        library=library,
        label=path.name,
    )


def resolve_text(
    text: str,
    source: str = "room",
    folder: Path | None = None,
    library: Path = ROOMS_DIR,
    label: str | None = None,
) -> ResolvedRoom:
    """Resolve room-file text, such as an upload or the editor's contents.

    `folder` is where relative `extends` paths start (the library when None);
    templates must be inside `library`. `label` names the text in positions
    (None means "the text itself", as in the editor).

    Raises:
        RoomFileError: The text isn't a valid room; problems carry positions.
    """
    try:
        document = _load(text, label, folder or library, library, ())
        return _resolve(document)
    except _Fail as failure:
        raise RoomFileError(source, [failure.record]) from failure
    except _Invalid as invalid:
        raise RoomFileError(source, invalid.problems) from invalid


class _Invalid(Exception):
    def __init__(self, problems: list[dict[str, Any]]):
        super().__init__("invalid")
        self.problems = problems


# ---------- loading and templates ----------


def _load(
    text: str,
    label: str | None,
    folder: Path,
    library: Path,
    chain: tuple[Path, ...],
) -> SrcDict:
    try:
        tree = parse_text(text)
    except RoomTextError as error:
        pos = Pos(label, error.line, error.column) if error.line else None
        raise _Fail(error.message, pos) from error
    document = _annotate(tree, label)
    if not isinstance(document, SrcDict):
        raise _Fail("a room file must be a map of fields", Pos(label, 1, 1))
    if "extends" not in document:
        return document
    reference = document["extends"]
    pos = document.key_pos.get("extends")
    if not isinstance(reference, str):
        raise _Fail("extends must be a file path", pos)
    if len(chain) >= MAX_DEPTH:
        raise _Fail(f"templates nest more than {MAX_DEPTH} deep", pos)
    path = _template_path(reference, folder, library, pos)
    if path in chain:
        raise _Fail(f"templates extend each other in a loop ({reference})", pos)
    if path.stat().st_size > MAX_BYTES:
        raise _Fail(f"{reference} is over 1 MB", pos)
    base = _load(
        path.read_text(),
        str(path.relative_to(library)),
        path.parent,
        library,
        (*chain, path),
    )
    own = SrcDict(
        {k: v for k, v in document.items() if k != "extends"}, pos=document.pos
    )
    own.key_pos = document.key_pos
    return _merge(base, own)


def _template_path(
    reference: str, folder: Path, library: Path, pos: Pos | None
) -> Path:
    root = library.resolve()
    for start in (folder, library):
        candidate = (start / reference).resolve()
        if candidate.is_relative_to(root) and candidate.is_file():
            if candidate.suffix not in ROOM_SUFFIXES:
                raise _Fail(f"{reference} isn't a room file", pos)
            return candidate
        if not candidate.is_relative_to(root):
            raise _Fail(f"{reference} is outside the room library", pos)
    raise _Fail(f"template {reference} not found", pos)


def _annotate(node: Any, label: str | None) -> Any:
    """Turn a parsed tree into SrcDict/SrcList with positions and plain scalars."""
    if isinstance(node, CommentedMap):
        result = SrcDict(pos=Pos(label, node.lc.line + 1, node.lc.col + 1))
        for key, value in node.items():
            line, column = node.lc.key(key)
            result[str(key)] = _annotate(value, label)
            result.key_pos[str(key)] = Pos(label, line + 1, column + 1)
        return result
    if isinstance(node, CommentedSeq):
        result = SrcList(pos=Pos(label, node.lc.line + 1, node.lc.col + 1))
        for index, value in enumerate(node):
            item = _annotate(value, label)
            if isinstance(item, SrcDict | SrcList) and item.pos is None:
                line, column = node.lc.item(index)
                item.pos = Pos(label, line + 1, column + 1)
            result.append(item)
        return result
    return to_plain(node)


# ---------- merging ----------


def _copy(node: Any) -> Any:
    if isinstance(node, SrcDict):
        result = SrcDict({k: _copy(v) for k, v in node.items()}, pos=node.pos)
        result.key_pos = dict(node.key_pos)
        return result
    if isinstance(node, SrcList):
        result = SrcList((_copy(v) for v in node), pos=node.pos)
        result.ops = list(node.ops)
        return result
    return node


def _merge(base: SrcDict, over: SrcDict, top: bool = True) -> SrcDict:
    result = _copy(base)
    for key, value in over.items():
        pos = over.key_pos.get(key)
        if top and key == "remove":
            if not isinstance(value, list) or not all(
                isinstance(k, str) for k in value
            ):
                raise _Fail("remove must be a list of field names", pos)
            for name in value:
                result.pop(name, None)
            continue
        if value is None:
            result.pop(key, None)
            result.key_pos.pop(key, None)
            continue
        current = result.get(key)
        if (
            isinstance(current, list)
            and isinstance(value, dict)
            and value
            and set(value) <= LIST_OPS
        ):
            merged = (
                _copy(current) if isinstance(current, SrcList) else SrcList(current)
            )
            merged.ops.append((value, pos))
            result[key] = merged
        elif isinstance(current, SrcDict) and isinstance(value, SrcDict):
            result[key] = _merge(current, value, top=False)
        else:
            result[key] = _copy(value)
        if pos:
            result.key_pos[key] = pos
    return result


# ---------- vars, patterns and list operations ----------


def _resolve(document: SrcDict) -> ResolvedRoom:
    variables = _variables(document)
    _substitute(document, variables, [])
    room_doc = _finalise(
        SrcDict({k: v for k, v in document.items() if k not in SOURCE_KEYS})
    )
    room_doc.key_pos = document.key_pos
    room_doc.pos = document.pos
    room = _validate_room(room_doc)
    defaults = document.get("scenario") or SrcDict()
    if not isinstance(defaults, dict):
        raise _Fail("scenario must be a map", document.key_pos.get("scenario"))
    scenario = _scenario(room, defaults, [], defaults)
    named = []
    scenarios = document.get("scenarios") or SrcDict()
    if not isinstance(scenarios, SrcDict):
        raise _Fail(
            "scenarios must be a map of name: overrides",
            document.key_pos.get("scenarios"),
        )
    for name, spec in scenarios.items():
        pos = scenarios.key_pos.get(name)
        if not isinstance(spec, SrcDict):
            raise _Fail(f"scenario {name} must be a map of overrides", pos)
        named.append(_named(name, spec, room, room_doc, defaults, pos))
    named += _matrix(document, room, room_doc, defaults, {n.name for n in named})
    sources = {
        (key, item.get("name")): ItemSource(
            getattr(item, "pos", None), getattr(item, "from_pattern", False)
        )
        for key in LIST_KEYS
        for item in room_doc.get(key) or []
        if isinstance(item, dict)
    }
    return ResolvedRoom(room, scenario, named, _plain(room_doc), sources)


def _variables(document: SrcDict) -> dict[str, float]:
    raw = document.get("vars") or {}
    if not isinstance(raw, dict):
        raise _Fail("vars must be a map", document.key_pos.get("vars"))
    values: dict[str, float] = {}
    pending = dict(raw)
    while pending:
        progressed = False
        for name, value in list(pending.items()):
            try:
                result = substitute(value, values)
            except ExpressionError:
                continue
            if isinstance(result, bool) or not isinstance(result, int | float):
                pos = raw.key_pos.get(name) if isinstance(raw, SrcDict) else None
                raise _Fail(f"var {name} must be a number", pos)
            values[name] = result
            del pending[name]
            progressed = True
        if not progressed:
            name, value = next(iter(pending.items()))
            pos = raw.key_pos.get(name) if isinstance(raw, SrcDict) else None
            try:
                substitute(value, values)
            except ExpressionError as error:
                raise _Fail(f"var {name}: {error}", pos) from error
    return values


def _substitute(node: Any, variables: dict[str, float], path: list) -> None:
    if isinstance(node, SrcDict):
        for key, value in node.items():
            if key == "vars" and not path:
                continue
            if isinstance(value, dict | list):
                _substitute(value, variables, [*path, key])
            else:
                node[key] = _evaluate(
                    value, variables, node.key_pos.get(key), [*path, key]
                )
    elif isinstance(node, SrcList):
        for index, value in enumerate(node):
            if isinstance(value, dict | list):
                _substitute(value, variables, [*path, index])
            else:
                node[index] = _evaluate(value, variables, node.pos, [*path, index])
        for op, _ in node.ops:
            _substitute(op, variables, path)
    elif isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, dict | list):
                _substitute(value, variables, [*path, key])
            else:
                node[key] = _evaluate(value, variables, None, [*path, key])
    elif isinstance(node, list):
        for index, value in enumerate(node):
            if isinstance(value, dict | list):
                _substitute(value, variables, [*path, index])
            else:
                node[index] = _evaluate(value, variables, None, [*path, index])


def _evaluate(
    value: Any, variables: dict[str, float], pos: Pos | None, path: list
) -> Any:
    try:
        return substitute(value, variables)
    except ExpressionError as error:
        raise _Fail(str(error), pos, path) from error


def _finalise(document: SrcDict) -> SrcDict:
    """Expand patterns and apply list operations in every object list.

    Components then become the obstacles, people, heat sources and fans they
    hold (C81).
    """
    footprint = document.get("footprint") or []
    for key, default_name in LIST_KEYS.items():
        if key in document and isinstance(document[key], list):
            document[key] = _finalise_list(
                document[key], default_name, footprint, document.key_pos.get(key)
            )
    if "components" in document:
        _place_components(document)
    return document


COMPONENT_LISTS = ("obstacles", "people", "heat_sources", "fans")


def _place_components(document: SrcDict) -> None:
    """Replace `components` with their library items, moved and turned into place."""
    from simulation.library import find_item

    pos = document.key_pos.get("components")
    for component in document.pop("components") or []:
        where = getattr(component, "pos", None) or pos
        if not isinstance(component, dict) or "model" not in component:
            raise _Fail("a component needs `model` and `at`", where)
        try:
            item = find_item("components", str(component["model"]))
        except KeyError as error:
            raise _Fail(str(error).strip("'\""), where) from error
        at = component.get("at") or [0, 0]
        turns = int(component.get("rotate", 0)) // 90 % 4
        if int(component.get("rotate", 0)) % 90:
            raise _Fail("rotate a component by a multiple of 90 degrees", where)
        prefix = component.get("name") or item["model"]
        for key in COMPONENT_LISTS:
            parts = _expand_items(item.get(key) or [], LIST_KEYS[key], [], where)
            if not parts:
                continue
            target = document.get(key)
            if not isinstance(target, list):
                target = SrcList(pos=where)
                document[key] = target
            for part in parts:
                placed = SrcDict(_turned(dict(part), turns, at), pos=where)
                placed["name"] = f"{prefix} {part.get('name', LIST_KEYS[key])}"
                target.append(placed)


def _turned(item: dict, turns: int, at: list) -> dict:
    """Return a component's item turned by quarter turns, then moved into place."""
    x, y, z = item["centre"]
    for _ in range(turns):
        x, y = -y, x
    item["centre"] = [x + float(at[0]), y + float(at[1]), z]
    if "size" in item and turns % 2:
        sx, sy, sz = item["size"]
        item["size"] = [sy, sx, sz]
    if "direction" in item:
        dx, dy, dz = item["direction"]
        for _ in range(turns):
            dx, dy = -dy, dx
        item["direction"] = [dx, dy, dz]
    return item


def _finalise_list(
    items: list, default_name: str, footprint: list, pos: Pos | None
) -> SrcList:
    result = SrcList(pos=getattr(items, "pos", pos))
    result.extend(_expand_items(items, default_name, footprint, pos))
    for op, op_pos in getattr(items, "ops", []):
        _apply_op(result, op, op_pos, default_name, footprint)
    return result


def _expand_items(
    items: list, default_name: str, footprint: list, pos: Pos | None
) -> list:
    expanded = []
    for item in items:
        item_pos = getattr(item, "pos", None) or pos
        if isinstance(item, dict) and "pattern" in item:
            spec, base = item.get("pattern"), item.get("item")
            if not isinstance(spec, dict) or not isinstance(base, dict):
                raise _Fail("a pattern item needs `pattern` and `item` maps", item_pos)
            try:
                copies = expand(dict(spec), dict(base), default_name, footprint)
            except PatternError as error:
                raise _Fail(str(error), item_pos) from error
            for copy in copies:
                made = SrcDict(copy, pos=item_pos)
                made.from_pattern = True
                expanded.append(made)
        else:
            expanded.append(item)
    return expanded


def _apply_op(
    items: SrcList, op: dict, pos: Pos | None, default_name: str, footprint: list
) -> None:
    names = [item.get("name") if isinstance(item, dict) else None for item in items]
    for name in op.get("remove") or []:
        if name not in names:
            raise _Fail(f"no item named {name!r} to remove", pos)
    keep = [i for i, n in enumerate(names) if n not in set(op.get("remove") or [])]
    kept = [items[i] for i in keep]
    for name, changes in (op.get("set") or {}).items():
        matches = [
            item for item in kept if isinstance(item, dict) and item.get("name") == name
        ]
        if not matches:
            raise _Fail(f"no item named {name!r} to set", pos)
        if not isinstance(changes, dict):
            raise _Fail(f"set {name}: changes must be a map", pos)
        for item in matches:
            item.update(changes)
    added = op.get("add") or []
    if not isinstance(added, list):
        raise _Fail("add must be a list of items", pos)
    kept.extend(_expand_items(added, default_name, footprint, pos))
    items[:] = kept


# ---------- validation and scenarios ----------


def _validate_room(document: SrcDict) -> Room:
    try:
        return Room.model_validate(_plain(document))
    except ValidationError as error:
        problems = []
        for detail in error.errors():
            path = [step for step in detail["loc"] if isinstance(step, str | int)]
            problems.append(problem(detail["msg"], find_pos(document, path), path))
        raise _Invalid(problems) from error


def find_pos(tree: Any, path: list[str | int]) -> Pos | None:
    """Return the position of the node at `path`, or of its nearest ancestor."""
    found = getattr(tree, "pos", None)
    node = tree
    for step in path:
        if isinstance(node, dict) and step in node:
            found = getattr(node, "key_pos", {}).get(step) or found
            node = node[step]
        elif isinstance(node, list) and isinstance(step, int) and 0 <= step < len(node):
            found = (
                getattr(node[step], "pos", None) or getattr(node, "pos", None) or found
            )
            node = node[step]
        else:
            break
    return found


def _plain(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _plain(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_plain(v) for v in node]
    return node


def _scenario(
    room: Room, defaults: dict, path: list, source: Any, *more: dict
) -> Scenario:
    fields = room.default_scenario().model_dump()
    for overrides in (defaults, *more):
        for key, value in overrides.items():
            if key not in Scenario.model_fields:
                pos = getattr(overrides, "key_pos", {}).get(key)
                raise _Fail(f"unknown scenario field {key!r}", pos, [*path, key])
            fields[key] = value
    try:
        return Scenario.model_validate(fields)
    except ValidationError as error:
        problems = []
        for detail in error.errors():
            key = detail["loc"][0] if detail["loc"] else None
            holder = next((o for o in reversed((defaults, *more)) if key in o), source)
            pos = getattr(holder, "key_pos", {}).get(key) or getattr(
                source, "pos", None
            )
            problems.append(problem(f"scenario: {detail['msg']}", pos, [*path, key]))
        raise _Invalid(problems) from error


MAX_MATRIX = 64


def _matrix(
    document: SrcDict, room: Room, room_doc: SrcDict, defaults: dict, taken: set[str]
) -> list[NamedScenario]:
    """Return a named scenario for every combination in `matrix` (C83).

    `matrix: {supply_flow_m3_h: [1800, 2780], fans_on: [0, 4]}` gives four,
    named like `supply_flow_m3_h=1800, fans_on=0`.
    """
    spec = document.get("matrix")
    if spec is None:
        return []
    pos = document.key_pos.get("matrix")
    if not isinstance(spec, dict) or not spec:
        raise _Fail("matrix must be a map of input: [values]", pos)
    names = list(spec)
    for key in names:
        if not isinstance(spec[key], list) or not spec[key]:
            raise _Fail(f"matrix {key} must be a list of values", pos)
    combos = list(itertools.product(*(spec[k] for k in names)))
    if len(combos) > MAX_MATRIX:
        raise _Fail(f"matrix makes {len(combos)} scenarios; at most {MAX_MATRIX}", pos)
    scenarios = []
    for values in combos:
        name = ", ".join(f"{k}={v}" for k, v in zip(names, values, strict=True))
        if name in taken:
            continue
        overrides = SrcDict(dict(zip(names, values, strict=True)), pos=pos)
        scenarios.append(_named(name, overrides, room, room_doc, defaults, pos))
    return scenarios


def _named(
    name: str,
    spec: SrcDict,
    room: Room,
    room_doc: SrcDict,
    defaults: dict,
    pos: Pos | None,
) -> NamedScenario:
    overrides = SrcDict({k: v for k, v in spec.items() if k != "room"}, pos=spec.pos)
    overrides.key_pos = spec.key_pos
    changed_room = None
    if "room" in spec:
        change = spec["room"]
        if not isinstance(change, SrcDict):
            raise _Fail(f"scenario {name}: room must be a map of changes", pos)
        changed_doc = _finalise(_merge(room_doc, change, top=True))
        changed_room = _validate_room(changed_doc)
    scenario = _scenario(
        changed_room or room, defaults, ["scenarios", name], spec, overrides
    )
    return NamedScenario(name, scenario, changed_room)
