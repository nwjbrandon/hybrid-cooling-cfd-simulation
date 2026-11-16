"""Put the envelope's heat and the radiant share of gains where they belong (part 03).

- **Walls and glazing respond to the air.** Each external wall's opaque part and
  its glazing band are a semi-implicit source in the air cells beside them,
  Q = U A (T_out - T_air): the heat through the wall falls as the air next to
  it warms, instead of being fixed before the run. U-values include the inside
  and outside surface films, so T_air is the room-side temperature they assume.
  (Part 03 planned wall patches with `externalWallHeatFluxTemperature`; in the
  Boussinesq solver that needs a `kappa` field the solver doesn't have, and the
  coded fallback needs a compiler the image doesn't have. The source gives the
  same responsive heat.)
- **Sun lands on the floor.** Solar gain is radiant: it heats the floor patch
  the glazing projects onto along the sun's direction, and reaches the air from
  the floor.
- **Radiant gains heat surfaces.** The radiant share of people, lights and
  equipment goes to the cells along the floor, ceiling and walls, by area,
  since with adiabatic surfaces all absorbed radiation is convected back.
"""

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from simulation.case.mesh_grid import MeshGrid, inside_polygon, near_segment
from simulation.loads import Loads
from simulation.room import Room


@dataclass(frozen=True)
class EnvelopeZone:
    """Air beside an external wall or its glazing: Q = U A (T_out - T_air)."""

    name: str
    labels: NDArray[np.int64]
    ua_w_k: float
    outdoor_c: float
    edge: int
    part: str
    """`opaque` or `glass`."""


@dataclass(frozen=True)
class SurfaceHeat:
    """Heat absorbed by a surface and convected into the air cells along it."""

    name: str
    kind: str
    """`sun`, or `radiant` for the radiant share of internal gains."""
    labels: NDArray[np.int64]
    watts: float


def wall_layer(
    room: Room, edge: int, grid: MeshGrid, centres: NDArray, fluid: NDArray[np.bool_]
) -> NDArray[np.bool_]:
    """Return the air cells one cell deep along a footprint edge."""
    start = room.footprint[edge]
    end = room.footprint[(edge + 1) % len(room.footprint)]
    middle = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
    vertical = abs(start[0] - end[0]) < 1e-9
    horizontal = abs(start[1] - end[1]) < 1e-9
    reach = (
        grid.local_size(0, middle[0])
        if vertical
        else grid.local_size(1, middle[1])
        if horizontal
        else max(grid.local_size(0, middle[0]), grid.local_size(1, middle[1]))
    )
    return near_segment(centres, start, end, 0.55 * reach + 1e-9) & fluid


def envelope_zones(
    room: Room,
    loads: Loads,
    grid: MeshGrid,
    centres: NDArray[np.float64],
    fluid: NDArray[np.bool_],
) -> list[EnvelopeZone]:
    """Return the opaque and glazed air layers of each external wall."""
    zones = []
    for index, wall in enumerate(loads.walls):
        layer = wall_layer(room, wall.edge, grid, centres, fluid)
        low, high = wall.glass_band_m
        in_band = (centres[:, 2] >= low) & (centres[:, 2] <= high)
        parts = [("opaque", layer & ~in_band, wall.opaque_w_k)]
        if wall.glass_w_k > 0:
            parts.append(("glass", layer & in_band, wall.glass_w_k))
        for part, mask, ua in parts:
            if ua <= 0:
                continue
            labels = np.flatnonzero(mask)
            if not len(labels):
                labels = np.flatnonzero(layer)
            if not len(labels):
                continue
            zones.append(
                EnvelopeZone(
                    name=f"wall_{index}_{part}",
                    labels=labels,
                    ua_w_k=ua,
                    outdoor_c=loads.outdoor_c,
                    edge=wall.edge,
                    part=part,
                )
            )
    return zones


def floor_layer(grid: MeshGrid, centres: NDArray, fluid: NDArray[np.bool_]) -> NDArray:
    """Return the air cells in the lowest layer of the grid."""
    return fluid & (centres[:, 2] < grid.z[1])


def sun_patch(
    room: Room,
    loads: Loads,
    index: int,
    grid: MeshGrid,
    centres: NDArray[np.float64],
    fluid: NDArray[np.bool_],
) -> NDArray[np.int64]:
    """Return the floor cells the sun reaches through a wall's glazing.

    The glazing band, projected along the sun's direction (square on to the
    wall, at its design altitude) onto the floor: a strip from z_sill / tan(alt)
    to z_head / tan(alt) into the room, along the wall's length.
    """
    wall = loads.walls[index]
    start = np.asarray(room.footprint[wall.edge], dtype=float)
    end = np.asarray(room.footprint[(wall.edge + 1) % len(room.footprint)], dtype=float)
    along = end - start
    length = float(np.linalg.norm(along))
    along /= length
    normal = np.array([-along[1], along[0]])
    middle = (start + end) / 2 + 0.05 * normal
    if not inside_polygon(np.array([[*middle, 0.0]]), room.footprint)[0]:
        normal = -normal
    tangent = math.tan(math.radians(wall.sun_altitude_deg))
    near, far = (z / tangent for z in wall.glass_band_m)
    floor = floor_layer(grid, centres, fluid)
    offset = centres[:, :2] - start
    s = offset @ along
    d = offset @ normal
    patch = floor & (s >= 0) & (s <= length) & (d >= near) & (d <= far)
    if not patch.any():
        patch = floor & (s >= 0) & (s <= length) & (d >= 0) & (d <= max(far, 1.0))
    return np.flatnonzero(patch)


def surface_heat(
    room: Room,
    loads: Loads,
    grid: MeshGrid,
    centres: NDArray[np.float64],
    fluid: NDArray[np.bool_],
) -> list[SurfaceHeat]:
    """Return the sun patches and the radiant share of internal gains on surfaces."""
    surfaces = []
    for index, wall in enumerate(loads.walls):
        if wall.solar_w <= 0:
            continue
        labels = sun_patch(room, loads, index, grid, centres, fluid)
        if len(labels):
            surfaces.append(SurfaceHeat(f"sun_{index}", "sun", labels, wall.solar_w))
    radiant = sum(h.radiant_w for h in loads.heat)
    if radiant <= 0:
        return surfaces
    floor_area = room.floor_area_m2()
    wall_area = room.perimeter_m() * room.height_m
    total = 2 * floor_area + wall_area
    walls = np.zeros(len(centres), dtype=bool)
    for edge in range(len(room.footprint)):
        walls |= wall_layer(room, edge, grid, centres, fluid)
    layers = {
        "floor": (floor_layer(grid, centres, fluid), floor_area),
        "ceiling": (fluid & (centres[:, 2] > grid.z[-2]), floor_area),
        "walls": (walls, wall_area),
    }
    for name, (mask, area) in layers.items():
        labels = np.flatnonzero(mask)
        if len(labels):
            surfaces.append(
                SurfaceHeat(
                    f"radiant_{name}", "radiant", labels, radiant * area / total
                )
            )
    return surfaces
