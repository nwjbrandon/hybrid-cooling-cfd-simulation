"""Pick the grid cells that are air, and those that carry heat or fan sources."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from simulation.case.mesh_grid import (
    MeshGrid,
    inside_box,
    inside_disc,
    inside_polygon,
    near_segment,
)
from simulation.loads import Loads
from simulation.room import Room, Vec3

FAN_DISC_THICKNESS_M = 0.2


@dataclass(frozen=True)
class HeatZone:
    """Cells that share a heat source, in watts."""

    name: str
    labels: NDArray[np.int64]
    watts: float


@dataclass(frozen=True)
class FanZone:
    """Cells whose mean velocity is held at the fan's rated flow."""

    name: str
    labels: NDArray[np.int64]
    direction: Vec3
    flow_m3_s: float
    cross_section_m2: float

    @property
    def velocity(self) -> Vec3:
        """Return the mean velocity that carries the rated flow through the zone."""
        speed = self.flow_m3_s / self.cross_section_m2
        return tuple(speed * c for c in self.direction)  # type: ignore[return-value]


@dataclass(frozen=True)
class CellSelection:
    """The air cells and the source zones within them."""

    fluid: NDArray[np.int64]
    heat: list[HeatZone]
    fans: list[FanZone]


def select_cells(
    room: Room, loads: Loads, grid: MeshGrid, wall_watts: list[float]
) -> CellSelection:
    """Return the air cells and a zone per heat source, fan and external wall.

    A source smaller than a cell is grown to one cell, so every source lands on at
    least one air cell. `wall_watts` is the heat through each external wall, in
    the order of `loads.walls`.
    """
    centres = grid.centres()
    fluid = inside_polygon(centres, room.footprint)
    for obstacle in room.obstacles:
        fluid &= ~inside_box(centres, *_grown(obstacle.bounds(), grid, grow=False))
    if not fluid.any():
        raise ValueError("The room has no air cells: check the footprint")

    heat = [
        HeatZone(
            name=f"heat_{index}",
            labels=_pick(
                centres,
                fluid,
                inside_box(centres, *_grown(_box(source.centre, source.size), grid)),
                source.centre,
            ),
            watts=source.watts,
        )
        for index, source in enumerate(loads.heat)
    ]
    for index, (wall, watts) in enumerate(zip(loads.walls, wall_watts, strict=True)):
        start = room.footprint[wall.edge]
        end = room.footprint[(wall.edge + 1) % len(room.footprint)]
        midpoint = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2, room.height_m / 2)
        # One cell deep: the size of the cells next to the wall, across it.
        reach = max(
            grid.local_size(0, midpoint[0]) if start[0] == end[0] else 0.0,
            grid.local_size(1, midpoint[1]) if start[1] == end[1] else 0.0,
        ) or max(grid.local_size(0, midpoint[0]), grid.local_size(1, midpoint[1]))
        heat.append(
            HeatZone(
                name=f"wall_{index}",
                labels=_pick(
                    centres, fluid, near_segment(centres, start, end, reach), midpoint
                ),
                watts=watts,
            )
        )

    fans = []
    for index, fan in enumerate(loads.fans):
        largest = max(grid.local_size(a, fan.centre[a]) for a in range(3))
        radius = max(fan.diameter_m / 2, 0.6 * largest)
        thickness = max(FAN_DISC_THICKNESS_M, 1.01 * largest)
        labels = _pick(
            centres,
            fluid,
            inside_disc(centres, fan.centre, fan.direction, radius, thickness),
            fan.centre,
        )
        fans.append(
            FanZone(
                name=f"fan_{index}",
                labels=labels,
                direction=fan.direction,
                flow_m3_s=fan.flow_m3_s,
                cross_section_m2=_cross_section(
                    labels, centres[labels], fan.direction, grid
                ),
            )
        )
    return CellSelection(fluid=np.flatnonzero(fluid), heat=heat, fans=fans)


def _cross_section(
    labels: NDArray[np.int64],
    centres: NDArray[np.float64],
    direction: Vec3,
    grid: MeshGrid,
) -> float:
    """Return the zone's mean area across the flow: its volume over its depth."""
    axis = np.asarray(direction)
    sizes = grid.label_sizes(labels)
    along = centres @ axis
    step = float((np.abs(axis) @ sizes.T).mean())
    thickness = float(np.ptp(along)) + step
    volume = float(np.prod(sizes, axis=1).sum())
    return volume / thickness


def _box(centre: Vec3, size: Vec3) -> tuple[Vec3, Vec3]:
    low = tuple(c - s / 2 for c, s in zip(centre, size, strict=True))
    high = tuple(c + s / 2 for c, s in zip(centre, size, strict=True))
    return low, high  # type: ignore[return-value]


def _grown(
    bounds: tuple[Vec3, Vec3], grid: MeshGrid, grow: bool = True
) -> tuple[Vec3, Vec3]:
    if not grow:
        return bounds
    low, high = list(bounds[0]), list(bounds[1])
    for axis in range(3):
        spacing = grid.local_size(axis, (low[axis] + high[axis]) / 2)
        if high[axis] - low[axis] < spacing:
            middle = (low[axis] + high[axis]) / 2
            low[axis] = middle - 0.51 * spacing
            high[axis] = middle + 0.51 * spacing
    return tuple(low), tuple(high)  # type: ignore[return-value]


def _pick(
    centres: NDArray[np.float64],
    fluid: NDArray[np.bool_],
    shape: NDArray[np.bool_],
    fallback: Vec3,
) -> NDArray[np.int64]:
    labels = np.flatnonzero(shape & fluid)
    if len(labels):
        return labels
    candidates = np.flatnonzero(fluid)
    distance = np.linalg.norm(centres[candidates] - np.asarray(fallback), axis=1)
    return candidates[[int(np.argmin(distance))]]
