"""Read OpenFOAM ascii fields and the outlet temperature history."""

import re
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_VECTOR = re.compile(rf"\(\s*({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s*\)")


def read_internal_field(path: Path, cells: int) -> NDArray[np.float64]:
    """Return a field's cell values: shape (cells,) for scalars, (cells, 3) for vectors.

    Raises:
        ValueError: The file has no internalField or the wrong number of values.
    """
    text = path.read_text()
    start = text.find("internalField")
    if start < 0:
        raise ValueError(f"{path.name} has no internalField")
    first_line = text[start : text.index("\n", start)]
    if "nonuniform" not in first_line:
        return _uniform(first_line.rstrip(";"), cells)
    body = text[start : text.find("boundaryField", start)]
    is_vector = "List<vector>" in body
    values = body[body.index("(") + 1 : body.rindex(")")]
    if is_vector:
        array = np.array(_VECTOR.findall(values), dtype=float)
    else:
        array = np.array(values.split(), dtype=float)
    if len(array) != cells:
        raise ValueError(f"{path.name} has {len(array)} values, expected {cells}")
    return array


def _uniform(head: str, cells: int) -> NDArray[np.float64]:
    value = head.split("uniform", 1)[1].strip()
    match = _VECTOR.match(value)
    if match:
        return np.tile(np.array(match.groups(), dtype=float), (cells, 1))
    return np.full(cells, float(value))


def latest_time_dir(case_dir: Path) -> Path:
    """Return the highest numbered time folder in a case."""
    times = [
        p for p in case_dir.iterdir() if p.is_dir() and re.fullmatch(_NUMBER, p.name)
    ]
    if not times:
        raise FileNotFoundError(f"No time folders in {case_dir}")
    return max(times, key=lambda p: float(p.name))


def read_outlet_history(case_dir: Path) -> NDArray[np.float64]:
    """Return the outlet's flow-weighted temperature in kelvin, by iteration."""
    files = sorted(case_dir.glob("postProcessing/outletT/*/surfaceFieldValue.dat"))
    rows = [
        tuple(float(v) for v in line.split()[:2])
        for path in files
        for line in path.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    return np.array(rows, dtype=float).reshape(-1, 2)
