"""Describe the uniform background grid and pick its cells by shape.

`blockMesh` builds one hex block over the room's bounding box. Its cells are
numbered with x fastest, then y, then z, so a cell's label is
`i + nx * (j + ny * k)`, and every selection below is a label array in that order.
"""

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from simulation.room import Room, Vec3

MeshPreset = Literal["coarse", "medium", "fine"]

CELL_SIZE_M: dict[str, float] = {"coarse": 0.25, "medium": 0.15, "fine": 0.1}


@dataclass(frozen=True)
class MeshGrid:
    """A uniform grid of hex cells over a box."""

    origin: Vec3
    counts: tuple[int, int, int]
    spacing: Vec3

    @property
    def cell_count(self) -> int:
        """Return the number of cells before trimming to the room."""
        nx, ny, nz = self.counts
        return nx * ny * nz

    @property
    def cell_volume_m3(self) -> float:
        """Return one cell's volume."""
        dx, dy, dz = self.spacing
        return dx * dy * dz

    def corner(self) -> Vec3:
        """Return the corner opposite the origin."""
        return tuple(  # type: ignore[return-value]
            o + n * d
            for o, n, d in zip(self.origin, self.counts, self.spacing, strict=True)
        )

    def centres(self) -> NDArray[np.float64]:
        """Return every cell centre as an (n, 3) array, in label order."""
        axes = [
            o + (np.arange(n) + 0.5) * d
            for o, n, d in zip(self.origin, self.counts, self.spacing, strict=True)
        ]
        z, y, x = np.meshgrid(axes[2], axes[1], axes[0], indexing="ij")
        return np.column_stack([x.ravel(), y.ravel(), z.ravel()])

    def indices(self, points: NDArray[np.float64]) -> NDArray[np.int64]:
        """Return the (i, j, k) grid index of each point as an (n, 3) array."""
        origin = np.asarray(self.origin)
        spacing = np.asarray(self.spacing)
        counts = np.asarray(self.counts)
        index = np.floor((points - origin) / spacing).astype(np.int64)
        return np.clip(index, 0, counts - 1)


def grid_for_room(room: Room, preset: MeshPreset) -> MeshGrid:
    """Return a grid over the room's bounding box at the preset's cell size."""
    target = CELL_SIZE_M[preset]
    xs = [p[0] for p in room.footprint]
    ys = [p[1] for p in room.footprint]
    extents = (max(xs) - min(xs), max(ys) - min(ys), room.height_m)
    counts = tuple(max(2, math.ceil(e / target - 1e-9)) for e in extents)
    spacing = tuple(e / n for e, n in zip(extents, counts, strict=True))
    return MeshGrid(
        origin=(min(xs), min(ys), 0.0),
        counts=counts,  # type: ignore[arg-type]
        spacing=spacing,  # type: ignore[arg-type]
    )


def inside_polygon(
    points: NDArray[np.float64], polygon: list[tuple[float, float]]
) -> NDArray[np.bool_]:
    """Return which points lie inside a polygon in plan, by ray casting."""
    x, y = points[:, 0], points[:, 1]
    inside = np.zeros(len(points), dtype=bool)
    count = len(polygon)
    for i in range(count):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % count]
        if y1 == y2:
            continue
        spans = (y1 > y) != (y2 > y)
        crossing = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
        inside ^= spans & (x < crossing)
    return inside


def inside_box(points: NDArray[np.float64], low: Vec3, high: Vec3) -> NDArray[np.bool_]:
    """Return which points lie inside an axis-aligned box."""
    return np.all((points >= np.asarray(low)) & (points <= np.asarray(high)), axis=1)


def inside_disc(
    points: NDArray[np.float64],
    centre: Vec3,
    axis: Vec3,
    radius: float,
    thickness: float,
) -> NDArray[np.bool_]:
    """Return which points lie inside a disc: a short cylinder around `axis`."""
    offset = points - np.asarray(centre)
    direction = np.asarray(axis) / np.linalg.norm(axis)
    along = offset @ direction
    across = np.linalg.norm(offset - np.outer(along, direction), axis=1)
    return (np.abs(along) <= thickness / 2) & (across <= radius)


def near_segment(
    points: NDArray[np.float64],
    start: tuple[float, float],
    end: tuple[float, float],
    distance: float,
) -> NDArray[np.bool_]:
    """Return which points lie within `distance` of a segment, in plan."""
    a = np.asarray(start)
    b = np.asarray(end)
    ab = b - a
    plan = points[:, :2]
    share = np.clip(((plan - a) @ ab) / float(ab @ ab), 0.0, 1.0)
    nearest = a + np.outer(share, ab)
    return np.linalg.norm(plan - nearest, axis=1) <= distance
