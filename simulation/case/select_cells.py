"""Pick the grid cells that are air, and those that carry heat or fan sources."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from simulation.case.device_zones import (
    DeviceZones,
    fan_solids,
    fan_zones,
    supply_zones,
)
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
    """The air cells and the source zones within them.

    `fans` holds fixed-velocity fan zones (the first plan's model, kept per room
    as `fan_model: fixed_velocity`); `devices` holds the momentum and box zones
    of diffusers and thrust fans, and bladeless bodies.
    """

    fluid: NDArray[np.int64]
    heat: list[HeatZone]
    fans: list[FanZone]
    devices: DeviceZones | None = None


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
    thrust = room.fan_model == "thrust"
    solids, bodies = fan_solids(loads.fans, grid, centres) if thrust else (None, [])
    if solids is not None:
        fluid &= ~solids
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

    labels = np.flatnonzero(fluid)
    areas = [
        opening_area_m2(_box(s.centre, s.size), grid, labels) for s in loads.supplies
    ]
    momentum, velocity, warnings = supply_zones(
        loads.supplies, room, grid, centres, fluid, areas
    )
    if thrust:
        momentum += fan_zones(loads.fans, grid, centres, fluid, bodies)
        for fan in loads.fans:
            if not fan.calibrated:
                warnings.append(
                    f"{fan.name}: thrust {fan.thrust_n:.2f} N from its flow and disc, "
                    "uncalibrated: give `speeds` with a measured thrust"
                )
    devices = DeviceZones(
        momentum,
        velocity,
        bodies,
        solids if solids is not None else fluid & False,
        warnings,
    )
    fans = []
    for index, fan in enumerate([] if thrust else loads.fans):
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
    return CellSelection(fluid=labels, heat=heat, fans=fans, devices=devices)


def opening_area_m2(item_bounds: tuple[Vec3, Vec3], grid: MeshGrid, fluid) -> float:
    """Return the area of the boundary faces an opening's patch takes.

    The faces `topoSet` picks: those on the room's boundary, next to an air cell,
    whose centres lie in the opening's box (grown to half a cell where it is
    thinner). On a graded grid faces differ in size, so they are summed.
    """
    low, high = (list(b) for b in item_bounds)
    normal = int(np.argmin([hi - lo for lo, hi in zip(low, high, strict=True)]))
    for axis in range(3):
        size = grid.local_size(axis, (low[axis] + high[axis]) / 2)
        if high[axis] - low[axis] < size:
            middle = (low[axis] + high[axis]) / 2
            low[axis], high[axis] = middle - 0.51 * size, middle + 0.51 * size
    centres = grid.centres()[fluid]
    sizes = grid.label_sizes(np.asarray(fluid))
    plane = (low[normal] + high[normal]) / 2
    touching = np.abs(centres[:, normal] - plane) <= 0.5 * sizes[:, normal] + 1e-9
    inside = np.ones(len(centres), dtype=bool)
    for axis in range(3):
        if axis != normal:
            inside &= (centres[:, axis] >= low[axis]) & (centres[:, axis] <= high[axis])
    picked = sizes[touching & inside]
    in_plane = [a for a in range(3) if a != normal]
    return float((picked[:, in_plane[0]] * picked[:, in_plane[1]]).sum())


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
