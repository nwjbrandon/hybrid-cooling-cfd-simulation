"""Write Python values as OpenFOAM dictionary files."""

import os
from pathlib import Path

FoamValue = str | int | float | tuple | list | dict


def foam_file(path: Path, foam_class: str, body: dict[str, FoamValue]) -> None:
    """Write `body` to `path` as an OpenFOAM dictionary with a FoamFile header."""
    header = {
        "version": 2.0,
        "format": "ascii",
        "class": foam_class,
        "object": path.name,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    text = format_entries({"FoamFile": header}) + "\n" + format_entries(body)
    write_atomically(path, text)


def write_atomically(path: Path, text: str) -> None:
    """Replace a file in one step, so a running solver never reads half of it.

    The solver re-reads `controlDict`, `fvSolution` and `fvSchemes` while it runs
    (`runTimeModifiable`), and the run rewrites them to change relaxation, turn on
    averaging or stop; a plain write can be read half done.
    """
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(text)
    os.replace(partial, path)


def format_entries(entries: dict[str, FoamValue], indent: int = 0) -> str:
    """Return dictionary entries, one per line, with sub-dictionaries in braces.

    A tuple is an inline list `(a b c)`, a list is a multi-line list, and a string
    is written as it is, so it can hold a keyword, a regex key or `uniform 0`.
    """
    pad = "    " * indent
    lines = []
    for key, value in entries.items():
        if isinstance(value, dict):
            lines.append(f"{pad}{key}")
            lines.append(f"{pad}{{")
            lines.append(format_entries(value, indent + 1))
            lines.append(f"{pad}}}")
        elif isinstance(value, list):
            lines.append(f"{pad}{key}")
            lines.append(format_list(value, indent))
            lines[-1] += ";"
        else:
            lines.append(f"{pad}{key} {format_value(value)};")
    return "\n".join(lines)


def format_list(items: list, indent: int = 0) -> str:
    """Return a multi-line list; dictionaries in it are written in braces."""
    pad = "    " * indent
    lines = [f"{pad}("]
    for item in items:
        if isinstance(item, dict):
            lines.append(f"{pad}    {{")
            lines.append(format_entries(item, indent + 2))
            lines.append(f"{pad}    }}")
        else:
            lines.append(f"{pad}    {format_value(item)}")
    lines.append(f"{pad})")
    return "\n".join(lines)


def format_value(value: FoamValue) -> str:
    """Return one value: a number, a word or an inline list."""
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float):
        return f"{value:.8g}"
    if isinstance(value, tuple):
        return "(" + " ".join(format_value(v) for v in value) + ")"
    return str(value)
