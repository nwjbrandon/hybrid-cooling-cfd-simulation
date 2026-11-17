"""Start a run from a previous run's result on the same mesh (part 12, section 2).

A scenario change (a different flow, supply temperature or number of people)
leaves the mesh as it was, so the new run can start from the old run's final
fields instead of still air. The fields are copied cell for cell, which is only
right when the two meshes are the same cell for cell: every run records a mesh
signature (a hash of the grid, the air cells and the patches) and a warm start
is used only when the signatures match; otherwise the run starts cold and says
why.

The warm case starts at iteration `WARM_START_ITERATION`, past the heat and
fan ramp (300) and the switch to second-order turbulence (500), so the sources
are at full strength and the schemes are final from the first iteration. The
settling and averaging rules are unchanged; they count from the iteration, so a
warm run reaches them after a few hundred iterations instead of 2,000.
"""

import hashlib
import re
import shutil
from pathlib import Path

import numpy as np

from simulation.case.read_fields import latest_time_dir

WARM_START_ITERATION = 1700
FIELDS = ("U", "p_rgh", "p", "T", "k", "epsilon", "nut", "alphat", "co2", "age", "h2o")
_INTERNAL = re.compile(
    r"^internalField\b.*?(?=^boundaryField\b)", re.MULTILINE | re.DOTALL
)


class WarmStartError(ValueError):
    """The source run can't seed this one: why, for the run's summary."""


def mesh_signature(grid_lines: list, fluid: np.ndarray, patch_faces: dict) -> str:
    """Return a hash of the mesh: grid lines, air cells and patch sizes."""
    digest = hashlib.sha256()
    for lines in grid_lines:
        digest.update(np.asarray(lines, dtype=np.float64).tobytes())
    digest.update(np.asarray(fluid, dtype=np.int64).tobytes())
    for name in sorted(patch_faces):
        digest.update(f"{name}:{patch_faces[name]};".encode())
    return digest.hexdigest()[:16]


def internal_field(text: str) -> str:
    """Return a field file's `internalField` entry, up to `boundaryField`.

    Raises:
        WarmStartError: The file has no internalField.
    """
    match = _INTERNAL.search(text)
    if not match:
        raise WarmStartError("a field file has no internalField")
    return match.group(0)


def seed_fields(case_dir: Path, source_case: Path) -> list[str]:
    """Copy the source's final internal fields into this case's `0`, then move it.

    Boundary conditions stay this case's own (the new scenario's flows and
    temperatures). Returns the fields copied.

    Raises:
        WarmStartError: The source has no result to start from.
    """
    source_time = latest_time_dir(source_case)
    if source_time.name == "0":
        raise WarmStartError("the source run has no result")
    start = case_dir / "0"
    copied = []
    for name in FIELDS:
        ours, theirs = start / name, source_time / name
        if not ours.exists() or not theirs.exists():
            continue
        text = ours.read_text()
        block = internal_field(theirs.read_text(errors="replace"))
        found = _INTERNAL.search(text)
        if not found:
            raise WarmStartError(f"0/{name} has no internalField")
        ours.write_text(text[: found.start()] + block + text[found.end() :])
        copied.append(name)
    if "U" not in copied or "T" not in copied:
        raise WarmStartError("the source run's U or T is missing")
    target = case_dir / str(WARM_START_ITERATION)
    if target.exists():
        shutil.rmtree(target)
    start.rename(target)
    return copied
