"""Pick the grid cells that are air, and those that carry heat or fan sources."""

from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from simulation.case.device_zones import (
    DeviceZones,
    VelocityZone,
    fan_solids,
    fan_zones,
    supply_zones,
)
from simulation.case.envelope_zones import (
    EnvelopeZone,
    SurfaceHeat,
    envelope_zones,
    surface_heat,
)
from simulation.case.mesh_grid import (
    MeshGrid,
    inside_box,
    inside_disc,
    inside_polygon,
)
from simulation.case.people_zones import PorosityZone, people_cells
from simulation.case.solids import solid_cells
from simulation.loads import Loads
from simulation.openings import curtain_velocity, opening_geometry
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
    envelope: list[EnvelopeZone] = field(default_factory=list)
    surfaces: list[SurfaceHeat] = field(default_factory=list)
    outside: NDArray[np.int64] = field(default_factory=lambda: np.zeros(0, np.int64))
    """Air cells in O2 openings' buffers: meshed, but not part of the room."""
    porosity: list[PorosityZone] = field(default_factory=list)
    """Crowds that drag on the air crossing them."""
    bodies: list[tuple[tuple, tuple]] = field(default_factory=list)
    """People cut out of the mesh (P2), as (low, high) blocks."""

    def fixed_heat_w(self) -> float:
        """Return the heat that doesn't depend on the air: sources, radiant, sun."""
        return sum(z.watts for z in self.heat) + sum(s.watts for s in self.surfaces)


def crevices(fluid: NDArray[np.bool_], grid: MeshGrid) -> NDArray[np.bool_]:
    """Return a cabin's air cells with solid both above and below them.

    Where the staircased lining leaves a cell one layer high, air can't move
    vertically, the vertical velocity solves to exactly zero, and OpenFOAM's
    buoyancyTurbSource divides by it (a floating-point exception, PR 17). Such
    cells are made solid, again until none are left.
    """
    nx, ny, nz = grid.counts
    dense = fluid.reshape(nz, ny, nx).copy()
    removed = np.zeros_like(dense)
    while True:
        above = np.zeros_like(dense)
        below = np.zeros_like(dense)
        above[:-1] = dense[1:]
        below[1:] = dense[:-1]
        shut = dense & ~above & ~below
        if not shut.any():
            return removed.ravel()
        dense &= ~shut
        removed |= shut


def main_air(fluid: NDArray[np.bool_], grid: MeshGrid) -> NDArray[np.bool_]:
    """Return the air cells joined to the largest body of air, face to face.

    A curved lining or a crowd of obstacles can leave pockets of air cells shut
    in by solid on every side: no air reaches them, their velocity solves to
    exactly zero, and the buoyancy source divides by it (a floating-point
    exception on iteration 1 in a cabin section, PR 17). They are made solid.
    """
    from scipy import ndimage

    nx, ny, nz = grid.counts
    dense = fluid.reshape(nz, ny, nx)
    labels, count = ndimage.label(dense)
    if count <= 1:
        return fluid
    sizes = np.bincount(labels.ravel())
    sizes[0] = 0
    return (labels == int(np.argmax(sizes))).ravel()


def select_cells(room: Room, loads: Loads, grid: MeshGrid) -> CellSelection:
    """Return the air cells and a zone per heat source, fan and external wall.

    A source smaller than a cell is grown to one cell, so every source lands on at
    least one air cell.
    """
    centres = grid.centres()
    inside = inside_polygon(centres, room.footprint)
    if room.section is not None:
        # A cabin: the cross-section in y-z, the same along the fuselage (part 14).
        across = np.column_stack([centres[:, 1], centres[:, 2], centres[:, 0]])
        inside &= inside_polygon(across, room.section)
    outside = np.zeros(len(centres), dtype=bool)
    for shape in opening_geometry(room):
        if shape.buffer_low and shape.buffer_high:
            outside |= inside_box(centres, shape.buffer_low, shape.buffer_high)
    outside &= ~inside
    fluid = inside | outside
    for solid in room.solids():
        fluid &= ~solid_cells(solid, centres)
    thrust = room.fan_model == "thrust"
    solids, bodies = fan_solids(loads.fans, grid, centres) if thrust else (None, [])
    if solids is not None:
        fluid &= ~solids
    crowd = people_cells(loads.people, grid, centres, fluid & inside)
    fluid &= ~crowd.solids
    if not fluid.any():
        raise ValueError("The room has no air cells: check the footprint")
    if room.section is not None:
        fluid &= ~crevices(fluid, grid)
    fluid &= main_air(fluid, grid)

    # Each source's convective share heats the air around it; its radiant share
    # goes to the room's surfaces (`surfaces`), and walls respond to the air
    # beside them (`envelope`), part 03.
    heat = [
        HeatZone(
            name=f"heat_{index}",
            labels=_pick(
                centres,
                fluid,
                crowd.heat_masks[source.name]
                if source.kind == "people" and source.name in crowd.heat_masks
                else inside_box(
                    centres, *_grown(_box(source.centre, source.size), grid)
                ),
                source.centre,
            ),
            watts=source.convective_w,
        )
        for index, source in enumerate(loads.heat)
    ]
    envelope = envelope_zones(room, loads, grid, centres, fluid & inside)
    surfaces = surface_heat(room, loads, grid, centres, fluid & inside)

    labels = np.flatnonzero(fluid)
    areas = [
        opening_area_m2(_box(s.centre, s.size), grid, labels) for s in loads.supplies
    ]
    momentum, velocity, warnings = supply_zones(
        loads.supplies, room, grid, centres, fluid, areas
    )
    velocity += _curtain_zones(room, grid, centres, fluid & inside)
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
        warnings + crowd.warnings,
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
    return CellSelection(
        fluid=labels,
        heat=heat,
        fans=fans,
        devices=devices,
        envelope=envelope,
        surfaces=surfaces,
        outside=np.flatnonzero(outside),
        porosity=crowd.porosity,
        bodies=crowd.bodies,
    )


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


def _curtain_zones(
    room: Room, grid: MeshGrid, centres: NDArray[np.float64], fluid: NDArray[np.bool_]
) -> list[VelocityZone]:
    """Return a held-velocity jet at the head of each door with an air curtain.

    The nozzle sits inside, across the door's width: one cell (or the nozzle's
    depth) deep from the wall and one cell tall under the door head (part 05).
    """
    zones = []
    for shape in opening_geometry(room):
        curtain = shape.opening.air_curtain
        if curtain is None:
            continue
        across = 0 if abs(shape.outward[0]) > abs(shape.outward[1]) else 1
        along = 1 - across
        wall = shape.low[across]
        deep = max(curtain.depth_m, grid.local_size(across, wall))
        tall = grid.local_size(2, shape.high[2] - 1e-6)
        inward = -shape.outward[across]
        distance = (centres[:, across] - wall) * inward
        mask = (
            fluid
            & (distance > 0)
            & (distance <= deep + 1e-9)
            & (centres[:, along] >= shape.low[along])
            & (centres[:, along] <= shape.high[along])
            & (centres[:, 2] <= shape.high[2])
            & (centres[:, 2] >= shape.high[2] - tall - 1e-9)
        )
        if mask.any():
            zones.append(
                VelocityZone(
                    name=f"curtain_{shape.index}",
                    device=f"{shape.opening.name} air curtain",
                    labels=np.flatnonzero(mask),
                    velocity=curtain_velocity(shape),
                )
            )
    return zones
