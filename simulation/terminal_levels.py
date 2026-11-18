"""Spaces on several storeys: which spaces stand over which (part 08).

A terminal's spaces may stand on top of one another: arrivals on the ground,
departures over them, a lounge over security, and a tall hall or escalator well
running through all of them. The plan is cut into rectangles at every x and y
of every space's outline (the plan cells); each cell knows which spaces stand
on it and at what heights. Exact for outlines whose edges run along x or y,
which stacked spaces must have; an overlap check for any outline.
"""

from dataclasses import dataclass
from itertools import combinations

import numpy as np

from simulation.room import Point

MIN_SLAB_M = 0.2
"""The least floor thickness between a space and the one above it."""


@dataclass(frozen=True)
class Stack:
    """A space in the plan: its outline and its floor and top heights."""

    id: str
    outline: list[Point]
    z0: float
    top: float


@dataclass
class PlanCells:
    """The plan cut at every outline's x and y; who stands on each cell."""

    xs: np.ndarray
    ys: np.ndarray
    stacks: list[Stack]
    on: np.ndarray
    """(len(stacks), nx, ny): whether each space covers each cell."""

    def spaces(self, i: int, j: int) -> list[Stack]:
        """Return the spaces standing on cell (i, j), lowest first."""
        found = [s for k, s in enumerate(self.stacks) if self.on[k, i, j]]
        return sorted(found, key=lambda s: s.z0)

    def covered(self) -> np.ndarray:
        """Return which cells any space covers, (nx, ny)."""
        return self.on.any(axis=0)


def plan_cells(stacks: list[Stack]) -> PlanCells:
    """Cut the plan at every outline's corners and find who covers each cell."""
    from simulation.case.mesh_grid import inside_polygon

    xs = np.unique(np.round([p[0] for s in stacks for p in s.outline], 6))
    ys = np.unique(np.round([p[1] for s in stacks for p in s.outline], 6))
    cx, cy = (xs[1:] + xs[:-1]) / 2, (ys[1:] + ys[:-1]) / 2
    gx, gy = np.meshgrid(cx, cy, indexing="ij")
    centres = np.column_stack([gx.ravel(), gy.ravel()])
    on = np.array(
        [inside_polygon(centres, s.outline).reshape(gx.shape) for s in stacks]
    )
    return PlanCells(xs, ys, stacks, on)


def rectilinear(outline: list[Point]) -> bool:
    """Return whether every edge of an outline runs along x or y."""
    return all(
        abs(a[0] - b[0]) < 1e-9 or abs(a[1] - b[1]) < 1e-9
        for a, b in zip(outline, outline[1:] + outline[:1], strict=True)
    )


def stacked(cells: PlanCells) -> bool:
    """Return whether any two spaces share plan area (one stands over another)."""
    return bool((cells.on.sum(axis=0) > 1).any())


def overlap_problems(stacks: list[Stack]) -> list[str]:
    """Return each pair of spaces that overlap, or stand with no floor between."""
    if len(stacks) < 2:
        return []
    cells = plan_cells(stacks)
    problems = []
    for (ka, a), (kb, b) in combinations(enumerate(stacks), 2):
        if not (cells.on[ka] & cells.on[kb]).any():
            continue
        lower, upper = (a, b) if a.z0 <= b.z0 else (b, a)
        gap = upper.z0 - lower.top
        if gap < -1e-6:
            problems.append(
                f"spaces {a.id} and {b.id} overlap: in plan, and from "
                f"{upper.z0:g} to {min(a.top, b.top):g} m"
            )
        elif gap < MIN_SLAB_M - 1e-6:
            problems.append(
                f"space {upper.id} starts {gap:.2f} m above the top of {lower.id}: "
                f"leave a floor of at least {MIN_SLAB_M:g} m (raise its origin)"
            )
    return problems


def floor_levels(stacks: list[Stack]) -> list[float]:
    """Return the distinct floor heights spaces stand at, lowest first."""
    return sorted({round(s.z0, 3) for s in stacks})
