"""Model diffusers and fans as the momentum they put into the air (part 04).

Diffusers [SrebricChen02, ChenMoser91, Nielsen92]:

- **Momentum method** (ceiling 4-way, swirl, grilles, displacement panels,
  floor swirl and tiles): the supply patch over the gross face carries the
  exact flow; a source in the first layer of cells in front of it adds the
  momentum the real jet has and the patch lacks,
  dM = rho Q [(Q / A_k) d - (Q / A_patch) n], d the discharge direction and n
  the face's inward normal. A 4-way diffuser has four zones (one per side),
  a swirl diffuser six sectors.
- **Box method** (slots and long-throw nozzles, which the momentum method
  can't hold on room grids): the velocity in a box in front of the opening is
  held at the jet's speed there, V = K Q / (x sqrt(A_k)), from the throw.

Fans [Babich17, Babich22]: a fixed thrust spread over the disc's cells in eight
sectors, so a swirl force can turn around the axis, with a blocked hub for
ceiling and HVLS fans. A bladeless fan is a solid body with an intake and a jet
patch carrying its primary flow, plus the rest of its thrust in front of the jet
(decision 2, option B); when the body is under two cells across, it falls back
to a disc of the loop's size with the same thrust (option A).

Forces are in newtons here; the case divides them by rho for OpenFOAM's
per-unit-mass momentum equation.
"""

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from simulation.case.mesh_grid import MeshGrid, inside_box, inside_disc, inside_polygon
from simulation.constants import AIR_DENSITY_KG_M3
from simulation.loads import FanLoad, SupplyLoad
from simulation.room import Room, Vec3

DEFAULT_CEILING_ANGLE_DEG = 3.0
"""4-way diffusers blow 0 to 5 degrees below the ceiling (part 04)."""
SWIRL_SECTORS = 6
FAN_SECTORS = 8
FAN_DISC_THICKNESS_M = 0.2
SLOT_BOX_DEPTH_M = 0.36
# Throw constants V = K Q / (x sqrt(A_k)) when the catalogue gives none. A round
# jet decays as u_c = B U0 D / x with B about 5.8 [Hussein94] (to verify), which
# is K = 2 B / sqrt(pi) = 6.5. The slot value is a typical one (to verify).
NOZZLE_THROW_CONSTANT = 6.5
SLOT_THROW_CONSTANT = 3.0
TERMINAL_SPEED_M_S = 0.25
BODY_THICKNESS_SHARE = 0.5


@dataclass(frozen=True)
class MomentumZone:
    """Cells that share a momentum source: the total force (N) over them."""

    name: str
    device: str
    labels: NDArray[np.int64]
    force_n: Vec3


@dataclass(frozen=True)
class VelocityZone:
    """Cells whose velocity is held: the box method's jet."""

    name: str
    device: str
    labels: NDArray[np.int64]
    velocity: Vec3


@dataclass(frozen=True)
class BladelessBody:
    """A bladeless fan's solid body, its intake and jet faces, and its jet."""

    index: int
    name: str
    low: Vec3
    high: Vec3
    jet_box: tuple[Vec3, Vec3]
    intake_box: tuple[Vec3, Vec3]
    primary_flow_m3_s: float
    face_area_m2: float

    @property
    def jet_patch(self) -> str:
        """Return the jet patch's name."""
        return f"jet_{self.index}"

    @property
    def intake_patch(self) -> str:
        """Return the intake patch's name."""
        return f"intake_{self.index}"


@dataclass(frozen=True)
class DeviceZones:
    """Everything the devices add to the case."""

    momentum: list[MomentumZone]
    velocity: list[VelocityZone]
    bodies: list[BladelessBody]
    solids: NDArray[np.bool_]
    """Cells removed for fan hubs and bladeless bodies."""
    warnings: list[str]


# ---------- geometry helpers ----------


def inward_normal(centre: Vec3, size: Vec3, room: Room) -> tuple[int, Vec3]:
    """Return the face's normal axis and the unit normal pointing into the room."""
    axis = int(np.argmin(size))
    normal = [0.0, 0.0, 0.0]
    if axis == 2 and room.section is None:
        normal[2] = -1.0 if centre[2] > room.height_m / 2 else 1.0
    else:
        probe = list(centre)
        probe[axis] += 0.05
        normal[axis] = 1.0 if _in_air(probe, room) else -1.0
    return axis, tuple(normal)  # type: ignore[return-value]


def _in_air(point: list[float], room: Room) -> bool:
    """Return whether a point is in the room: its footprint, and a cabin's section."""
    inside = bool(inside_polygon(np.array([point]), room.footprint)[0])
    if inside and room.section is not None:
        across = np.array([[point[1], point[2], point[0]]])
        inside = bool(inside_polygon(across, room.section)[0])
    return inside


def _first_layer(
    centre: Vec3,
    size: Vec3,
    axis: int,
    normal: Vec3,
    grid: MeshGrid,
    centres: NDArray[np.float64],
    fluid: NDArray[np.bool_],
    depth_cells: int = 1,
) -> NDArray[np.int64]:
    """Return the air cells in front of a face, `depth_cells` deep."""
    low, high = list(centre), list(centre)
    for a in range(3):
        if a == axis:
            continue
        half = max(size[a] / 2, 0.51 * grid.local_size(a, centre[a]))
        low[a], high[a] = centre[a] - half, centre[a] + half
    step = grid.local_size(axis, centre[axis] + 0.5 * normal[axis] * 1e-3)
    reach = depth_cells * step
    if normal[axis] > 0:
        low[axis], high[axis] = centre[axis], centre[axis] + reach
    else:
        low[axis], high[axis] = centre[axis] - reach, centre[axis]
    return np.flatnonzero(inside_box(centres, tuple(low), tuple(high)) & fluid)


def _rotate_towards(direction: NDArray, towards: NDArray, degrees: float) -> NDArray:
    angle = math.radians(degrees)
    vector = math.cos(angle) * direction + math.sin(angle) * towards
    return vector / np.linalg.norm(vector)


# ---------- diffusers ----------


def supply_zones(
    supplies: list[SupplyLoad],
    room: Room,
    grid: MeshGrid,
    centres: NDArray[np.float64],
    fluid: NDArray[np.bool_],
    patch_areas: list[float],
) -> tuple[list[MomentumZone], list[VelocityZone], list[str]]:
    """Return the momentum and box zones for each supply.

    `patch_areas` is each supply patch's face area, which sets the momentum the
    patch already carries.
    """
    momentum: list[MomentumZone] = []
    velocity: list[VelocityZone] = []
    warnings: list[str] = []
    for index, supply in enumerate(supplies):
        axis, normal = inward_normal(supply.centre, supply.size, room)
        n = np.asarray(normal)
        q = supply.flow_m3_s
        if q <= 0:
            continue
        if supply.effective_area_typical:
            warnings.append(
                f"{supply.name}: no effective area given; using a typical "
                f"{supply.effective_area_m2:.3f} m² for a {supply.kind}"
            )
        a_patch = patch_areas[index] or supply.effective_area_m2
        a_k = supply.effective_area_m2
        if supply.kind in ("slot", "nozzle"):
            velocity.append(_box_zone(index, supply, axis, n, grid, centres, fluid))
            continue
        cells = _first_layer(
            supply.centre, supply.size, axis, normal, grid, centres, fluid
        )
        if not len(cells):
            continue
        if supply.kind in ("ceiling_4way", "swirl", "floor_swirl"):
            groups = _radial_groups(supply, axis, n, centres[cells])
        else:
            angle = supply.discharge_angle_deg or 0.0
            up = np.array([0.0, 0.0, 1.0]) if axis != 2 else _any_perpendicular(n)
            groups = [(np.ones(len(cells), dtype=bool), _rotate_towards(n, up, angle))]
        shares = len(groups)
        for group_index, (mask, direction) in enumerate(groups):
            if not mask.any():
                continue
            share = q / shares
            force = AIR_DENSITY_KG_M3 * share * (q / a_k * direction - q / a_patch * n)
            momentum.append(
                MomentumZone(
                    name=f"supply_{index}_jet_{group_index}",
                    device=supply.name,
                    labels=cells[mask],
                    force_n=tuple(float(v) for v in force),  # type: ignore[arg-type]
                )
            )
    return momentum, velocity, warnings


def _any_perpendicular(n: NDArray) -> NDArray:
    trial = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    vector = trial - (trial @ n) * n
    return vector / np.linalg.norm(vector)


def _radial_groups(
    supply: SupplyLoad, axis: int, n: NDArray, centres: NDArray[np.float64]
) -> list[tuple[NDArray[np.bool_], NDArray]]:
    """Split a ceiling or floor diffuser's cells by the direction they blow."""
    plane = [a for a in range(3) if a != axis]
    offset = centres[:, plane] - np.asarray(supply.centre)[plane]
    angle = supply.discharge_angle_deg
    tilt = DEFAULT_CEILING_ANGLE_DEG if angle is None else angle
    groups = []
    if supply.kind == "ceiling_4way":
        sides = [(0, 1.0), (0, -1.0), (1, 1.0), (1, -1.0)]
        dominant = np.abs(offset[:, 0]) >= np.abs(offset[:, 1])
        for p, sign in sides:
            along = offset[:, p] * sign
            mask = (dominant if p == 0 else ~dominant) & (along >= 0)
            outward = np.zeros(3)
            outward[plane[p]] = sign
            groups.append((mask, _rotate_towards(outward, n, tilt)))
        return groups
    # Swirl: six sectors, each blowing out and around at 45 degrees [ZhouHaghighat07].
    theta = np.arctan2(offset[:, 1], offset[:, 0])
    for sector in range(SWIRL_SECTORS):
        start = -math.pi + sector * 2 * math.pi / SWIRL_SECTORS
        mask = (theta >= start) & (theta < start + 2 * math.pi / SWIRL_SECTORS)
        middle = start + math.pi / SWIRL_SECTORS
        radial = np.zeros(3)
        tangential = np.zeros(3)
        radial[plane[0]], radial[plane[1]] = math.cos(middle), math.sin(middle)
        tangential[plane[0]], tangential[plane[1]] = -math.sin(middle), math.cos(middle)
        spiral = (radial + tangential) / math.sqrt(2)
        groups.append((mask, _rotate_towards(spiral, n, tilt)))
    return groups


def throw_constant(supply: SupplyLoad) -> float:
    """Return K in V = K Q / (x sqrt(A_k)), from the throw or by kind."""
    if supply.throw_constant:
        return supply.throw_constant
    if supply.throw_m:
        return (
            TERMINAL_SPEED_M_S
            * supply.throw_m
            * math.sqrt(supply.effective_area_m2)
            / supply.flow_m3_s
        )
    return NOZZLE_THROW_CONSTANT if supply.kind == "nozzle" else SLOT_THROW_CONSTANT


def _box_zone(
    index: int,
    supply: SupplyLoad,
    axis: int,
    n: NDArray,
    grid: MeshGrid,
    centres: NDArray[np.float64],
    fluid: NDArray[np.bool_],
) -> VelocityZone:
    step = grid.local_size(axis, supply.centre[axis])
    depth = max(2 * step, SLOT_BOX_DEPTH_M if supply.kind == "slot" else 2 * step)
    cells_deep = max(1, round(depth / step))
    cells = _first_layer(
        supply.centre, supply.size, axis, tuple(n), grid, centres, fluid, cells_deep
    )
    x = max(depth / 2, 1e-3)
    speed = (
        throw_constant(supply)
        * supply.flow_m3_s
        / (x * math.sqrt(supply.effective_area_m2))
    )
    angle = supply.discharge_angle_deg or 0.0
    down = np.array([0.0, 0.0, -1.0]) if axis != 2 else _any_perpendicular(n)
    direction = _rotate_towards(n, down, angle)
    return VelocityZone(
        name=f"supply_{index}_box",
        device=supply.name,
        labels=cells,
        velocity=tuple(float(v) for v in speed * direction),  # type: ignore[arg-type]
    )


# ---------- fans ----------


def fan_solids(
    fans: list[FanLoad], grid: MeshGrid, centres: NDArray[np.float64]
) -> tuple[NDArray[np.bool_], list[BladelessBody]]:
    """Return the cells blocked by hubs and bladeless bodies, and the bodies."""
    solid = np.zeros(len(centres), dtype=bool)
    bodies = []
    for index, fan in enumerate(fans):
        local = max(grid.local_size(a, fan.centre[a]) for a in range(3))
        if fan.kind == "bladeless":
            body = _bladeless_body(index, fan, local)
            if body is not None:
                solid |= inside_box(centres, body.low, body.high)
                bodies.append(body)
            continue
        hub_radius = fan.hub_fraction * fan.diameter_m / 2
        if hub_radius >= 0.5 * local:
            thickness = max(FAN_DISC_THICKNESS_M, 1.01 * local)
            solid |= inside_disc(
                centres, fan.centre, fan.direction, hub_radius, thickness
            )
    return solid, bodies


def _bladeless_body(index: int, fan: FanLoad, local: float) -> BladelessBody | None:
    """Return the body, or None when it is under two cells across (fallback A)."""
    direction = np.asarray(fan.direction)
    axis = int(np.argmax(np.abs(direction)))
    if all(s > 0 for s in fan.body_size):
        size = np.asarray(fan.body_size, dtype=float)
    else:
        size = np.full(3, fan.diameter_m)
        size[axis] = BODY_THICKNESS_SHARE * fan.diameter_m
    across = [size[a] for a in range(3) if a != axis]
    if min(across) < 2 * local:
        return None
    centre = np.asarray(fan.centre, dtype=float)
    low, high = centre - size / 2, centre + size / 2
    sign = 1.0 if direction[axis] > 0 else -1.0
    jet_plane = centre[axis] + sign * size[axis] / 2
    intake_plane = centre[axis] - sign * size[axis] / 2

    def face(plane: float) -> tuple[Vec3, Vec3]:
        a, b = low.copy(), high.copy()
        a[axis], b[axis] = plane - 0.51 * local, plane + 0.51 * local
        return tuple(a), tuple(b)  # type: ignore[return-value]

    return BladelessBody(
        index=index,
        name=fan.name,
        low=tuple(low),  # type: ignore[arg-type]
        high=tuple(high),  # type: ignore[arg-type]
        jet_box=face(jet_plane),
        intake_box=face(intake_plane),
        primary_flow_m3_s=fan.primary_flow_m3_s,
        face_area_m2=float(np.prod(across)),
    )


def fan_zones(
    fans: list[FanLoad],
    grid: MeshGrid,
    centres: NDArray[np.float64],
    fluid: NDArray[np.bool_],
    bodies: list[BladelessBody],
) -> list[MomentumZone]:
    """Return each fan's thrust zones: disc sectors, or the cells in front of a jet."""
    zones: list[MomentumZone] = []
    by_index = {body.index: body for body in bodies}
    for index, fan in enumerate(fans):
        axis = np.asarray(fan.direction)
        local = max(grid.local_size(a, fan.centre[a]) for a in range(3))
        body = by_index.get(index)
        if body is not None:
            zones.extend(_jet_zone(index, fan, body, axis, grid, centres, fluid))
            continue
        # At least 1.5 cells in radius and 2 cells deep: a small fan's thrust on one
        # to four coarse cells diverges (part 04, stability).
        radius = max(fan.diameter_m / 2, 1.5 * local)
        thickness = max(FAN_DISC_THICKNESS_M, 2.01 * local)
        disc = (
            inside_disc(centres, fan.centre, fan.direction, radius, thickness) & fluid
        )
        cells = np.flatnonzero(disc)
        if not len(cells):
            distance = np.linalg.norm(centres - np.asarray(fan.centre), axis=1)
            distance[~fluid] = np.inf
            cells = np.array([int(np.argmin(distance))])
        zones.extend(_sector_zones(index, fan, cells, centres, axis, grid))
    return zones


def _sector_zones(
    index: int,
    fan: FanLoad,
    cells: NDArray[np.int64],
    centres: NDArray[np.float64],
    axis: NDArray,
    grid: MeshGrid,
) -> list[MomentumZone]:
    """Split a disc into sectors: thrust by volume, swirl turning about the axis."""
    volumes = grid.volumes()[cells]
    offset = centres[cells] - np.asarray(fan.centre)
    radial = offset - np.outer(offset @ axis, axis)
    u = _any_perpendicular(axis)
    v = np.cross(axis, u)
    theta = np.arctan2(radial @ v, radial @ u)
    total = float(volumes.sum())
    zones = []
    for sector in range(FAN_SECTORS):
        start = -math.pi + sector * 2 * math.pi / FAN_SECTORS
        mask = (theta >= start) & (theta < start + 2 * math.pi / FAN_SECTORS)
        if sector == FAN_SECTORS - 1:
            mask |= theta >= math.pi
        if not mask.any():
            continue
        share = float(volumes[mask].sum()) / total
        middle = start + math.pi / FAN_SECTORS
        tangent = -math.sin(middle) * u + math.cos(middle) * v
        force = share * (fan.thrust_n * axis + fan.swirl_n * tangent)
        zones.append(
            MomentumZone(
                name=f"fan_{index}_sector_{sector}",
                device=fan.name,
                labels=cells[mask],
                force_n=tuple(float(f) for f in force),  # type: ignore[arg-type]
            )
        )
    if not zones:
        zones.append(
            MomentumZone(
                f"fan_{index}_sector_0",
                fan.name,
                cells,
                tuple(float(f) for f in fan.thrust_n * axis),  # type: ignore[arg-type]
            )
        )
    return zones


def _jet_zone(
    index: int,
    fan: FanLoad,
    body: BladelessBody,
    axis: NDArray,
    grid: MeshGrid,
    centres: NDArray[np.float64],
    fluid: NDArray[np.bool_],
) -> list[MomentumZone]:
    """The thrust the jet patch doesn't carry, in the first cells in front of it."""
    a = int(np.argmax(np.abs(axis)))
    sign = 1.0 if axis[a] > 0 else -1.0
    plane = (body.high if sign > 0 else body.low)[a]
    centre = list(fan.centre)
    centre[a] = plane
    size = [body.high[k] - body.low[k] for k in range(3)]
    size[a] = 0.0
    normal = [0.0, 0.0, 0.0]
    normal[a] = sign
    cells = _first_layer(
        tuple(centre), tuple(size), a, tuple(normal), grid, centres, fluid
    )
    carried = AIR_DENSITY_KG_M3 * body.primary_flow_m3_s**2 / body.face_area_m2
    extra = max(fan.thrust_n - carried, 0.0)
    if not len(cells) or extra <= 0:
        return []
    return [
        MomentumZone(
            name=f"fan_{index}_jet",
            device=fan.name,
            labels=cells,
            force_n=tuple(float(f) for f in extra * axis),  # type: ignore[arg-type]
        )
    ]
