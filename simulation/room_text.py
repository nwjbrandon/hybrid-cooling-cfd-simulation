"""Parse room files: YAML (or JSON, which YAML reads too) from disk or an upload.

Uploads are untrusted, so the parser refuses anchors and aliases (they allow
files that expand to exhaust memory), refuses tags other than YAML's plain
types (so nothing can ask for a Python object), and caps the size. It keeps
each node's line and column, so a validation error can say where it is.
"""

from collections.abc import Sequence
from io import StringIO
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError
from ruamel.yaml.events import AliasEvent, CollectionStartEvent, ScalarEvent
from ruamel.yaml.scalarbool import ScalarBoolean

MAX_BYTES = 1_000_000
PLAIN_TAGS = {
    f"tag:yaml.org,2002:{name}"
    for name in ("str", "int", "float", "bool", "null", "map", "seq")
}


class RoomTextError(ValueError):
    """A room file that can't be read, with where the problem is."""

    def __init__(
        self, message: str, line: int | None = None, column: int | None = None
    ):
        """Keep the message and its 1-based line and column, if known."""
        where = f" (line {line}, column {column})" if line is not None else ""
        super().__init__(f"{message}{where}")
        self.message = message
        self.line = line
        self.column = column


def parse_text(text: str) -> Any:
    """Parse YAML or JSON into a tree that remembers line and column.

    Raises:
        RoomTextError: The text is too big, isn't YAML, or uses a refused feature.
    """
    if len(text.encode()) > MAX_BYTES:
        raise RoomTextError(f"file is over {MAX_BYTES // 1_000_000} MB")
    yaml = YAML(typ="rt", pure=True)
    try:
        for event in yaml.parse(StringIO(text)):
            _refuse_unsafe(event)
        return yaml.load(text)
    except YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        problem = getattr(error, "problem", None) or str(error)
        raise RoomTextError(
            f"not valid YAML: {problem}",
            mark.line + 1 if mark else None,
            mark.column + 1 if mark else None,
        ) from error


def _refuse_unsafe(event: object) -> None:
    mark = getattr(event, "start_mark", None)
    line = mark.line + 1 if mark else None
    column = mark.column + 1 if mark else None
    if isinstance(event, AliasEvent):
        raise RoomTextError("aliases (*name) aren't allowed", line, column)
    if isinstance(event, ScalarEvent | CollectionStartEvent):
        if event.anchor:
            raise RoomTextError("anchors (&name) aren't allowed", line, column)
        tag = getattr(event, "tag", None)
        tag = getattr(tag, "value", tag)
        if tag is not None and tag not in PLAIN_TAGS and tag != "!":
            raise RoomTextError(f"tag {tag} isn't allowed", line, column)


def to_plain(node: Any) -> Any:
    """Return the parsed tree as plain dicts, lists and scalars."""
    if isinstance(node, dict):
        return {str(key): to_plain(value) for key, value in node.items()}
    if isinstance(node, list):
        return [to_plain(value) for value in node]
    if node is None or isinstance(node, bool | ScalarBoolean):
        return None if node is None else bool(node)
    for kind in (int, float, str):
        if isinstance(node, kind):
            return kind(node)
    return str(node)


def position(tree: Any, path: Sequence[str | int]) -> tuple[int, int] | None:
    """Return the 1-based line and column of the node at `path`, if known.

    Walks as far down `path` as the tree goes, so an error on a missing key
    points at the object that should hold it.
    """
    found: tuple[int, int] | None = None
    node = tree
    for step in path:
        if isinstance(node, CommentedMap) and step in node:
            line, column = node.lc.key(step)
            found = (line + 1, column + 1)
            node = node[step]
        elif (
            isinstance(node, CommentedSeq)
            and isinstance(step, int)
            and 0 <= step < len(node)
        ):
            line, column = node.lc.item(step)
            found = (line + 1, column + 1)
            node = node[step]
        else:
            break
    if found is None and isinstance(tree, CommentedMap | CommentedSeq):
        found = (tree.lc.line + 1, tree.lc.col + 1)
    return found
