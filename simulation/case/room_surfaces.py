"""The room's surfaces and their temperatures, from the solved air (part 06).

Each surface sits at the temperature of the air beside it, plus the heat it
passes divided by the inside surface coefficient h_in (7.7 W/m²K, ISO 6946):

- external walls and glazing: q = U (T_out - T_air), from the envelope zones;
- floor, ceiling and walls: the radiant share of internal gains they absorb;
- the sunlit floor strip: the sun through the glazing, over its area.

Obstacles are left out (their surfaces are small next to the room's). These
feed the per-point mean radiant temperature (`simulation.radiant_field`) and
SolarCal for people in the sun's beam.
"""

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from simulation.case.envelope_zones import floor_layer, wall_layer
from simulation.case.write_case import CasePlan
from simulation.comfort_metrics import solar_mrt_rise_k, sun_beam_w_m2
from simulation.constants import INSIDE_SURFACE_W_M2K
from simulation.radiant_field import Surface, clip, triangulate
from simulation.room import point_in_polygon


@dataclass(frozen=True)
class SunBeam:
    """The sun through one wall's glazing: where it enters and how strong it is."""

    start: NDArray[np.float64]
    end: NDArray[np.float64]
    inward: NDArray[np.float64]
    band_m: tuple[float, float]
    altitude_deg: float
    beam_w_m2: float


def _layer_mean(plan: CasePlan, air_c: NDArray, mask_all: NDArray) -> float:
    """Return the mean air temperature in a set of grid cells (by label mask)."""
    fluid = plan.selection.fluid
    picked = mask_all[fluid]
    return float(air_c[picked].mean()) if picked.any() else float(air_c.mean())


def _zone_mean(plan: CasePlan, air_c: NDArray, labels: NDArray) -> float:
    position = np.searchsorted(plan.selection.fluid, labels)
    return float(air_c[position].mean()) if len(labels) else float(air_c.mean())


def room_surfaces(
    plan: CasePlan, air_c: NDArray[np.float64]
) -> tuple[list[Surface], list[SunBeam]]:
    """Return the room's surfaces with their temperatures, and its sun beams."""
    room, grid, loads = plan.room, plan.grid, plan.loads
    h_in = INSIDE_SURFACE_W_M2K
    centres = grid.centres()
    fluid_mask = np.zeros(grid.cell_count, dtype=bool)
    fluid_mask[plan.selection.fluid] = True
    floor_area = room.floor_area_m2()
    wall_area = room.perimeter_m() * room.height_m
    radiant = {s.name: s.watts for s in plan.selection.surfaces if s.kind == "radiant"}
    floor_air = _layer_mean(plan, air_c, floor_layer(grid, centres, fluid_mask))
    ceiling_air = _layer_mean(plan, air_c, fluid_mask & (centres[:, 2] > grid.z[-2]))
    floor_c = floor_air + radiant.get("radiant_floor", 0.0) / floor_area / h_in
    ceiling_c = ceiling_air + radiant.get("radiant_ceiling", 0.0) / floor_area / h_in
    wall_rise = radiant.get("radiant_walls", 0.0) / wall_area / h_in
    footprint = room.footprint
    height = room.height_m
    surfaces: list[Surface] = []
    ceiling = triangulate([(x, y, height) for x, y in reversed(footprint)])
    surfaces.append(Surface("ceiling", ceiling, ceiling_c))
    beams: list[SunBeam] = []
    floor_triangles = list(triangulate([(x, y, 0.0) for x, y in footprint]))
    sunlit: list[tuple[NDArray, float]] = []
    envelope = {(z.edge, z.part): z for z in plan.selection.envelope}
    for wall in loads.walls:
        start = np.array([*footprint[wall.edge], 0.0])
        end = np.array([*footprint[(wall.edge + 1) % len(footprint)], 0.0])
        along = (end - start) / np.linalg.norm(end - start)
        inward = np.array([-along[1], along[0], 0.0])
        middle = (start + end) / 2 + 0.05 * inward
        if not point_in_polygon(middle[0], middle[1], footprint):
            inward = -inward
        if wall.solar_w > 0 and wall.glass_w_k > 0:
            low, high = wall.glass_band_m
            glass_area = np.linalg.norm(end - start) * (high - low)
            beam = sun_beam_w_m2(wall.solar_w, glass_area, wall.sun_altitude_deg)
            beams.append(
                SunBeam(
                    start, end, inward, wall.glass_band_m, wall.sun_altitude_deg, beam
                )
            )
            tangent = math.tan(math.radians(wall.sun_altitude_deg))
            near, far = low / tangent, high / tangent
            remaining = []
            for triangle in floor_triangles:
                origin_near = start + near * inward
                origin_far = start + far * inward
                remaining += clip(triangle, origin_near, -inward)
                for part in clip(triangle, origin_near, inward):
                    remaining += clip(part, origin_far, inward)
                    sunlit.extend(
                        (p, wall.solar_w) for p in clip(part, origin_far, -inward)
                    )
            floor_triangles = remaining
    sun_area = sum(_area(t) for t, _ in sunlit)
    if sunlit:
        solar = sum(w.solar_w for w in loads.walls if w.glass_w_k > 0)
        sun_c = floor_c + solar / max(sun_area, 1e-6) / h_in
        surfaces.append(
            Surface("sunlit floor", np.asarray([t for t, _ in sunlit]), sun_c)
        )
    if floor_triangles:
        surfaces.append(Surface("floor", np.asarray(floor_triangles), floor_c))
    for edge in range(len(footprint)):
        a = (*footprint[edge], 0.0)
        b = (*footprint[(edge + 1) % len(footprint)], 0.0)
        wall_cells = _layer_mean(
            plan, air_c, _edge_layer(plan, edge, centres, fluid_mask)
        )
        external = [w for w in loads.walls if w.edge == edge]
        if not external:
            quad = [a, b, (b[0], b[1], height), (a[0], a[1], height)]
            surfaces.append(
                Surface(f"wall {edge}", triangulate(quad), wall_cells + wall_rise)
            )
            continue
        wall = external[0]
        low, high = wall.glass_band_m
        bands = [(0.0, low, "opaque"), (low, high, "glass"), (high, height, "opaque")]
        for z0, z1, part in bands:
            if z1 - z0 < 1e-6:
                continue
            zone = envelope.get((edge, part)) or envelope.get((edge, "opaque"))
            if zone is None:
                temperature = wall_cells + wall_rise
            else:
                air = _zone_mean(plan, air_c, zone.labels)
                u = zone.ua_w_k / max(_zone_area(wall, height, part, plan, edge), 1e-6)
                temperature = air + u * (zone.outdoor_c - air) / h_in + wall_rise
            quad = [
                (a[0], a[1], z0),
                (b[0], b[1], z0),
                (b[0], b[1], z1),
                (a[0], a[1], z1),
            ]
            surfaces.append(
                Surface(f"wall {edge} {part}", triangulate(quad), temperature)
            )
    return surfaces, beams


def _area(triangle: NDArray) -> float:
    return float(
        np.linalg.norm(np.cross(triangle[1] - triangle[0], triangle[2] - triangle[0]))
        / 2
    )


def _zone_area(wall, height: float, part: str, plan: CasePlan, edge: int) -> float:
    length = plan.room.edge_length_m(edge)
    low, high = wall.glass_band_m
    glass = length * (high - low)
    return glass if part == "glass" else length * height - glass


def _edge_layer(plan: CasePlan, edge: int, centres: NDArray, fluid: NDArray) -> NDArray:
    return wall_layer(plan.room, edge, plan.grid, centres, fluid)


def solar_rise_k(
    points: NDArray[np.float64], beams: list[SunBeam]
) -> NDArray[np.float64]:
    """Return SolarCal's rise in mean radiant temperature at each point in a sun beam.

    A point is in the beam if the line from it towards the sun passes through
    the glazing: it meets the wall's plane within the wall's length and the
    glazing band.
    """
    rise = np.zeros(len(points))
    for beam in beams:
        along = beam.end - beam.start
        length = float(np.linalg.norm(along))
        along /= length
        tangent = math.tan(math.radians(beam.altitude_deg))
        distance = (points - beam.start) @ beam.inward
        s = (points - beam.start) @ along
        z_at_wall = points[:, 2] + distance * tangent
        lit = (distance > 0) & (s >= 0) & (s <= length)
        lit &= (z_at_wall >= beam.band_m[0]) & (z_at_wall <= beam.band_m[1])
        rise[lit] += solar_mrt_rise_k(beam.beam_w_m2)
    return rise
