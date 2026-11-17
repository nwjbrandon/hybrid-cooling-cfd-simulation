"""Read OpenFOAM ascii fields and the outlet temperature history."""

import re
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from numpy.typing import NDArray

if TYPE_CHECKING:
    from simulation.case.steady_state import Monitors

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
    """Return the returns' flow-weighted temperature in kelvin, by iteration."""
    return read_surface_history(case_dir, "outletT")


def read_surface_history(case_dir: Path, name: str) -> NDArray[np.float64]:
    """Return a `surfaceFieldValue` function object's (iteration, value) rows."""
    files = _time_files(case_dir, name, "surfaceFieldValue.dat")
    rows = [
        tuple(float(v) for v in line.split()[:2])
        for path in files
        for line in path.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    return np.array(rows, dtype=float).reshape(-1, 2)


def read_monitors(case_dir: Path) -> Monitors:
    """Return the occupied-zone point monitors: temperature and speed by iteration."""
    from simulation.case.steady_state import Monitors

    temps = _probe_rows(case_dir, "monitors", "T", vector=False)
    velocity = _probe_rows(case_dir, "monitors", "U", vector=True)
    rows = min(len(temps), len(velocity))
    if not rows:
        return Monitors.empty()
    iterations = temps[:rows, 0]
    speed = np.linalg.norm(velocity[:rows, 1:].reshape(rows, -1, 3), axis=2)
    return Monitors(iterations, temps[:rows, 1:], speed)


def _probe_rows(case_dir: Path, name: str, field: str, vector: bool) -> NDArray:
    files = _time_files(case_dir, name, field)
    rows = []
    for path in files:
        for line in path.read_text().splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            if vector:
                head = line.split("(", 1)[0].split()
                values = [float(head[0])] + [
                    float(v) for triple in _VECTOR.findall(line) for v in triple
                ]
            else:
                values = [float(v) for v in line.split()]
            rows.append(values)
    width = min((len(r) for r in rows), default=0)
    return np.array([r[:width] for r in rows], dtype=float).reshape(len(rows), width)


def read_patch_values(path: Path, patches: tuple[str, ...]) -> NDArray[np.float64]:
    """Return a scalar field's face values on the named patches, joined.

    Used for the `yPlus` field the solver writes at the end of a run.
    """
    text = path.read_text()
    boundary = text[text.find("boundaryField") :]
    values: list[float] = []
    for patch in patches:
        start = re.search(rf"\b{re.escape(patch)}\s*\{{", boundary)
        if not start:
            continue
        block = boundary[start.end() : boundary.find("}", start.end())]
        uniform = re.search(rf"value\s+uniform\s+({_NUMBER})", block)
        if uniform:
            values.append(float(uniform.group(1)))
            continue
        listed = re.search(
            r"value\s+nonuniform\s+List<scalar>\s*\d*\s*\(([^)]*)\)", block
        )
        if listed:
            values.extend(float(v) for v in listed.group(1).split())
    return np.array(values, dtype=float)


def read_volume_history(case_dir: Path, name: str) -> NDArray[np.float64]:
    """Return a `volFieldValue` function object's (iteration, value) rows."""
    files = _time_files(case_dir, name, "volFieldValue.dat")
    rows = [
        tuple(float(v) for v in line.split()[:2])
        for path in files
        for line in path.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    return np.array(rows, dtype=float).reshape(-1, 2)


def _time_files(case_dir: Path, name: str, file: str) -> list[Path]:
    """Return a function object's files in start-iteration order (restarts add some)."""
    from simulation.case.snapshots import time_folder_files

    return time_folder_files(case_dir / "postProcessing" / name, file)
