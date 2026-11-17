"""Apply the page's room-editor changes to a room file, keeping it as written.

The editor sends small operations (move this diffuser, add a fan, draw the
footprint). Each is applied to the YAML with `ruamel.yaml`'s round-trip mode,
so comments, key order, `extends`, `vars` and `pattern` blocks survive. Where
an object came from decides how it is changed:

- written in this file: the item itself changes;
- made by a pattern in this file: moving it moves the whole pattern, changing a
  property changes every copy, and removing one copy writes the pattern out as
  separate items without that copy;
- from a template: the change is written as `set`, `remove` or `add` under the
  list's name, which the loader applies on top of the template.

Operations (`op` names one):

- `{"op": "set", "key": "height_m", "value": 3.2}`: a top-level field (`null`
  deletes it);
- `{"op": "footprint", "points": [[x, y], ...]}`;
- `{"op": "add", "list": "fans", "item": {...}}`;
- `{"op": "update", "list": "supplies", "name": "...", "changes": {...}}`;
- `{"op": "move", "list": "supplies", "name": "...", "centre": [x, y, z]}`;
- `{"op": "remove", "list": "supplies", "name": "..."}`;
- `{"op": "repeat", "list": "obstacles", "name": "...", "pattern": {...}}`.
"""

from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from simulation.room_source import (
    LIST_KEYS,
    ROOMS_DIR,
    ItemSource,
    ResolvedRoom,
    RoomFileError,
    resolve_text,
)

TOP_LEVEL_FIELDS = {
    "id",
    "name",
    "description",
    "height_m",
    "outdoor_c",
    "rh_pct",
    "met",
    "clo",
}
MAX_OPS = 50


class EditError(ValueError):
    """An editor change that can't be applied; `problems` has positions if any."""

    def __init__(self, message: str, problems: list[dict[str, Any]] | None = None):
        """Keep the message and any problems the resulting file would have."""
        super().__init__(message)
        self.problems = problems or []


def apply_edits(
    text: str,
    ops: list[dict[str, Any]],
    folder: Path | None = None,
    library: Path = ROOMS_DIR,
) -> tuple[str, ResolvedRoom, list[str]]:
    """Apply operations in order; return the new text, its room and added names.

    Raises:
        EditError: An operation is malformed, names a missing object, or leaves
            the file invalid.
    """
    if len(ops) > MAX_OPS:
        raise EditError(f"at most {MAX_OPS} changes at once")
    added: list[str] = []
    resolved = _resolve(text, folder, library, "The file has errors; fix them first")
    for op in ops:
        tree = _yaml().load(text)
        name = _apply(tree, op, resolved)
        if name:
            added.append(name)
        text = _dump(tree)
        message = f"That change ({op.get('op')}) would make the room invalid"
        resolved = _resolve(text, folder, library, message)
    return text, resolved, added


def _resolve(
    text: str, folder: Path | None, library: Path, message: str
) -> ResolvedRoom:
    try:
        return resolve_text(text, "editor", folder=folder, library=library)
    except RoomFileError as error:
        raise EditError(message, error.problems) from error


def _yaml() -> YAML:
    yaml = YAML(typ="rt", pure=True)
    yaml.preserve_quotes = True
    yaml.width = 4096
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


def _dump(tree: Any) -> str:
    out = StringIO()
    _yaml().dump(tree, out)
    return out.getvalue()


def _apply(
    tree: CommentedMap, op: dict[str, Any], resolved: ResolvedRoom
) -> str | None:
    kind = op.get("op")
    if kind == "set":
        key = op.get("key")
        if key not in TOP_LEVEL_FIELDS:
            raise EditError(f"can't set {key!r} here")
        if op.get("value") is None:
            tree.pop(key, None)
        else:
            tree[key] = op["value"]
        return None
    if kind == "footprint":
        points = op.get("points")
        if not isinstance(points, list) or len(points) < 3:
            raise EditError("a footprint needs at least 3 points")
        tree["footprint"] = _flow([_flow([_round(v) for v in p]) for p in points])
        return None
    list_name = op.get("list")
    if list_name not in LIST_KEYS:
        raise EditError(f"unknown list {list_name!r}")
    if kind == "add":
        return _add(tree, list_name, dict(op.get("item") or {}), resolved)
    name = op.get("name")
    source = resolved.sources.get((list_name, name))
    if source is None:
        raise EditError(f"no {list_name} item named {name!r}")
    current = next(i for i in getattr(resolved.room, list_name) if i.name == name)
    if kind == "move":
        centre = [_round(v) for v in op.get("centre") or []]
        if len(centre) != 3:
            raise EditError("centre needs x, y and z")
        _move(tree, list_name, name, source, list(current.centre), centre)
    elif kind == "update":
        changes = op.get("changes")
        if not isinstance(changes, dict) or not changes:
            raise EditError("update needs a map of changes")
        _update(tree, list_name, name, source, changes)
    elif kind == "remove":
        _remove(tree, list_name, name, source, resolved)
    elif kind == "repeat":
        _repeat(tree, list_name, name, source, op.get("pattern"))
    else:
        raise EditError(f"unknown change {kind!r}")
    return None


# ---------- finding items ----------


def _find(tree: CommentedMap, list_name: str, source: ItemSource) -> tuple[Any, int]:
    """Return the sequence holding the item written at `source.pos`, and its index."""
    pos = source.pos
    container = tree.get(list_name)
    for seq in _sequences(container):
        for index, item in enumerate(seq):
            if (
                isinstance(item, CommentedMap)
                and pos is not None
                and (item.lc.line + 1, item.lc.col + 1) == (pos.line, pos.column)
            ):
                return seq, index
    raise EditError("couldn't find that object in the file")


def _sequences(container: Any) -> list[CommentedSeq]:
    if isinstance(container, CommentedSeq):
        return [container]
    if isinstance(container, CommentedMap) and isinstance(
        container.get("add"), CommentedSeq
    ):
        return [container["add"]]
    return []


def _in_this_file(source: ItemSource) -> bool:
    return source.pos is not None and source.pos.file is None


def _list_ops(tree: CommentedMap, list_name: str) -> CommentedMap:
    """Return the list's `add/remove/set` map in this file, making it if needed."""
    container = tree.get(list_name)
    if container is None:
        container = CommentedMap()
        tree[list_name] = container
    if not isinstance(container, CommentedMap):
        raise EditError(
            f"{list_name} is written out in full here, "
            "so the template's items aren't used"
        )
    return container


def _set_on_template_item(
    tree: CommentedMap, list_name: str, name: str, changes: dict[str, Any]
) -> None:
    ops = _list_ops(tree, list_name)
    sets = ops.get("set")
    if not isinstance(sets, CommentedMap):
        sets = CommentedMap()
        ops["set"] = sets
    entry = sets.get(name)
    if not isinstance(entry, CommentedMap):
        entry = _flow({})
        sets[name] = entry
    for key, value in changes.items():
        entry[key] = _node(value)


# ---------- operations ----------


def _add(
    tree: CommentedMap, list_name: str, item: dict[str, Any], resolved: ResolvedRoom
) -> str:
    existing = {i.name for i in getattr(resolved.room, list_name)}
    base = str(item.get("name") or LIST_KEYS[list_name])
    name, n = base, 1
    while name in existing:
        n += 1
        name = f"{base} {n}"
    item = {"name": name, **{k: v for k, v in item.items() if k != "name"}}
    node = _item_node(item)
    container = tree.get(list_name)
    if isinstance(container, CommentedSeq):
        container.append(node)
    elif isinstance(container, CommentedMap):
        adds = container.get("add")
        if not isinstance(adds, CommentedSeq):
            adds = CommentedSeq()
            container["add"] = adds
        adds.append(node)
    elif getattr(resolved.room, list_name):
        tree[list_name] = CommentedMap({"add": CommentedSeq([node])})
    else:
        tree[list_name] = CommentedSeq([node])
    return name


def _move(
    tree: CommentedMap,
    list_name: str,
    name: str,
    source: ItemSource,
    old: list[float],
    new: list[float],
) -> None:
    if not _in_this_file(source):
        _set_on_template_item(tree, list_name, name, {"centre": new})
        return
    seq, index = _find(tree, list_name, source)
    item = seq[index]
    if not source.from_pattern and "polygon" in item:
        # A polygon obstacle moves by shifting its outline, holes and heights.
        delta = [n - o for n, o in zip(new, old, strict=True)]
        shift = [
            [_round(p[0] + delta[0]), _round(p[1] + delta[1])] for p in item["polygon"]
        ]
        item["polygon"] = CommentedSeq([_flow(p) for p in shift])
        if item.get("holes"):
            item["holes"] = CommentedSeq(
                [
                    CommentedSeq(
                        [
                            _flow([_round(p[0] + delta[0]), _round(p[1] + delta[1])])
                            for p in hole
                        ]
                    )
                    for hole in item["holes"]
                ]
            )
        if item.get("z_m"):
            item["z_m"] = _flow([_round(z + delta[2]) for z in item["z_m"]])
        return
    if not source.from_pattern:
        item["centre"] = _flow(new)
        return
    pattern = item["pattern"]
    if not any(kind in pattern for kind in ("grid", "line", "rows")):
        raise EditError(
            "along_wall and fill patterns follow the walls; change the pattern instead"
        )
    delta = [round(n - o, 3) for n, o in zip(new, old, strict=True)]
    origin = list(pattern.get("origin") or [0, 0])
    if len(origin) == 3:
        pattern["origin"] = _flow([_shift(origin[k], delta[k]) for k in range(3)])
    else:
        pattern["origin"] = _flow([_shift(origin[k], delta[k]) for k in range(2)])
        if delta[2]:
            pattern["z"] = _shift(pattern.get("z", 0), delta[2])


def _shift(value: Any, delta: float) -> Any:
    if delta == 0:
        return value
    if isinstance(value, int | float) and not isinstance(value, bool):
        return _round(value + delta)
    text = str(value).strip()
    if text.startswith("${") and text.endswith("}"):
        sign = "+" if delta > 0 else "-"
        return DoubleQuotedScalarString(f"${{{text[2:-1]} {sign} {abs(delta):g}}}")
    raise EditError(f"can't shift {value!r}")


def _update(
    tree: CommentedMap,
    list_name: str,
    name: str,
    source: ItemSource,
    changes: dict[str, Any],
) -> None:
    if not _in_this_file(source):
        _set_on_template_item(tree, list_name, name, changes)
        return
    seq, index = _find(tree, list_name, source)
    item = seq[index]
    target = item["item"] if source.from_pattern else item
    for key, value in changes.items():
        if source.from_pattern and key in ("name", "centre"):
            raise EditError(f"{key} of a pattern copy can't be set on its own")
        if value is None:
            target.pop(key, None)
        else:
            target[key] = _node(value)


def _remove(
    tree: CommentedMap,
    list_name: str,
    name: str,
    source: ItemSource,
    resolved: ResolvedRoom,
) -> None:
    if not _in_this_file(source):
        ops = _list_ops(tree, list_name)
        removed = ops.get("remove")
        if not isinstance(removed, CommentedSeq):
            removed = _flow([])
            ops["remove"] = removed
        removed.append(name)
        return
    seq, index = _find(tree, list_name, source)
    if not source.from_pattern:
        del seq[index]
        return
    # Write the pattern out as separate items, leaving out the removed copy.
    copies = [
        item
        for item in getattr(resolved.room, list_name)
        if resolved.sources.get((list_name, item.name)) == source and item.name != name
    ]
    del seq[index]
    for offset, copy in enumerate(copies):
        written = copy.model_dump(mode="json", exclude_defaults=True)
        written |= {"name": copy.name, "centre": list(copy.centre)}
        seq.insert(index + offset, _item_node(written))


def _repeat(
    tree: CommentedMap,
    list_name: str,
    name: str,
    source: ItemSource,
    pattern: Any,
) -> None:
    if not isinstance(pattern, dict):
        raise EditError("repeat needs a pattern")
    if not _in_this_file(source) or source.from_pattern:
        raise EditError("only an item written in this file can become a pattern")
    seq, index = _find(tree, list_name, source)
    item = seq[index]
    spec = {k: v for k, v in pattern.items() if k != "origin"}
    spec["origin"] = list(item.get("centre", [0, 0, 0]))
    base = {k: v for k, v in item.items() if k != "centre"}
    node = CommentedMap()
    node["pattern"] = _node(spec, flow=True)
    node["item"] = _node(base, flow=True)
    seq[index] = node


# ---------- writing nodes ----------


def _round(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return value
    value = round(float(value), 3)
    return int(value) if value.is_integer() else value


def _flow(value: Any) -> Any:
    node = CommentedMap(value) if isinstance(value, dict) else CommentedSeq(value)
    node.fa.set_flow_style()
    return node


def _node(value: Any, flow: bool = True) -> Any:
    if isinstance(value, dict):
        node = CommentedMap((k, _node(v)) for k, v in value.items())
        if flow:
            node.fa.set_flow_style()
        return node
    if isinstance(value, list | tuple):
        return _flow([_node(v) for v in value])
    return _round(value)


def _item_node(item: dict[str, Any]) -> CommentedMap:
    """A new list item, written on one line like the library files."""
    return _node(item, flow=True)
