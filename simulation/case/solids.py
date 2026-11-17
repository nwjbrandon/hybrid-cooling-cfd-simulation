"""Solid cells and the occupied zone over several floors (part 07).

Obstacles may be polygons with holes, and levels are slabs with voids, so which
cells are solid, and which are within 0.1 to 1.8 m of the floor people stand
on, is decided in plan by polygon and then in height.
"""

import numpy as np
from numpy.typing import NDArray

from simulation.case.mesh_grid import inside_polygon
from simulation.constants import OCCUPIED_ZONE_M
from simulation.room import Obstacle, Point, Room


def in_plan(
    centres: NDArray[np.float64], outline: list[Point], holes: list[list[Point]]
) -> NDArray[np.bool_]:
    """Return which points lie inside an outline in plan and outside its holes."""
    inside = inside_polygon(centres, outline)
    for hole in holes:
        inside &= ~inside_polygon(centres, hole)
    return inside


def solid_cells(solid: Obstacle, centres: NDArray[np.float64]) -> NDArray[np.bool_]:
    """Return the cells whose centres are inside an obstacle or slab."""
    (x0, y0, z0), (x1, y1, z1) = solid.bounds()
    near = (
        (centres[:, 0] >= x0)
        & (centres[:, 0] <= x1)
        & (centres[:, 1] >= y0)
        & (centres[:, 1] <= y1)
        & (centres[:, 2] >= z0)
        & (centres[:, 2] <= z1)
    )
    if solid.polygon is None and not solid.holes:
        return near
    mask = np.zeros(len(centres), dtype=bool)
    mask[near] = in_plan(centres[near], solid.outline(), solid.holes)
    return mask


def floor_height(room: Room, centres: NDArray[np.float64]) -> NDArray[np.float64]:
    """Return the height of the floor under each point: the highest one below it."""
    below = np.zeros(len(centres))
    for z, outline, holes in sorted(room.floors(), key=lambda f: f[0]):
        if z == 0:
            continue
        over = (centres[:, 2] >= z) & in_plan(centres, outline, holes)
        below[over] = z
    return below


def occupied_cells(room: Room, centres: NDArray[np.float64]) -> NDArray[np.bool_]:
    """Return the points 0.1 to 1.8 m above the floor they stand over."""
    above = centres[:, 2] - floor_height(room, centres)
    return (above >= OCCUPIED_ZONE_M[0]) & (above <= OCCUPIED_ZONE_M[1])
