"""Doors and open sides: where they are, and how much air they exchange (part 05).

Formulas, used by the instant estimate and to check the CFD:

- buoyancy exchange through an open door, Q = (C_d / 3) W sqrt(g' H^3) with
  g' = g dT / T and C_d about 0.6; the neutral plane sits near mid-height
  [LaneSerff87, Linden99] (Steckler et al. measured an outflow coefficient of
  0.73 [Steckler82]);
- pressure-driven flow, Q = C_d A sqrt(2 dp / rho);
- per door cycle, V = (K / 3) W sqrt(g H^3 dT / T) t_open with
  K = 0.4 + 0.0045 dT at full scale, and a hinged door also pumps about half its
  swept volume (pi / 4) H W^2 [KielWilson89]; sliding doors let through 36 to
  79 % less than hinged [Tang13, Kalliomaki];
- stack pressure over a tall space, dp = rho g h dT / T.
"""

import math
from dataclasses import dataclass

from simulation.constants import AIR_DENSITY_KG_M3, GRAVITY_M_S2
from simulation.room import Opening, Room, point_in_polygon

DISCHARGE_COEFFICIENT = 0.6
KELVIN = 273.15
BUFFER_DOOR_HEIGHTS = 1.5
BUFFER_MIN_M, BUFFER_MAX_M = 2.0, 6.0


def buoyancy_exchange_m3_s(
    width_m: float,
    height_m: float,
    inside_c: float,
    outside_c: float,
    discharge: float = DISCHARGE_COEFFICIENT,
) -> float:
    """Return the air exchanged each way through an open door by buoyancy, m³/s."""
    delta = abs(outside_c - inside_c)
    mean_k = (inside_c + outside_c) / 2 + KELVIN
    reduced_gravity = GRAVITY_M_S2 * delta / mean_k
    return discharge / 3 * width_m * math.sqrt(reduced_gravity * height_m**3)


def pressure_flow_m3_s(
    area_m2: float, pressure_pa: float, discharge: float = DISCHARGE_COEFFICIENT
) -> float:
    """Return the flow through an opening driven by a pressure difference, m³/s."""
    return discharge * area_m2 * math.sqrt(2 * abs(pressure_pa) / AIR_DENSITY_KG_M3)


def door_cycle_m3(
    width_m: float,
    height_m: float,
    inside_c: float,
    outside_c: float,
    open_s: float,
    kind: str = "door_hinged",
) -> float:
    """Return the air let through in one door opening, m³ [KielWilson89].

    A sliding door's exchange is taken as 40 % below a hinged door's, inside
    the 36 to 79 % range measured [Tang13, Kalliomaki].
    """
    delta = abs(outside_c - inside_c)
    mean_k = (inside_c + outside_c) / 2 + KELVIN
    k = 0.4 + 0.0045 * delta
    volume = (
        k
        / 3
        * width_m
        * math.sqrt(GRAVITY_M_S2 * height_m**3 * delta / mean_k)
        * open_s
    )
    if kind == "door_hinged":
        volume += 0.5 * math.pi / 4 * height_m * width_m**2
    elif kind == "door_sliding":
        volume *= 0.6
    return volume


def stack_pressure_pa(height_m: float, inside_c: float, outside_c: float) -> float:
    """Return the stack pressure over a height, Pa."""
    mean_k = (inside_c + outside_c) / 2 + KELVIN
    return (
        AIR_DENSITY_KG_M3 * GRAVITY_M_S2 * height_m * abs(outside_c - inside_c) / mean_k
    )


@dataclass(frozen=True)
class OpeningGeometry:
    """Where an opening is: its wall, the plane, and the buffer beyond it (O2)."""

    index: int
    opening: Opening
    edge: int
    along: tuple[float, float]
    outward: tuple[float, float]
    low: tuple[float, float, float]
    high: tuple[float, float, float]
    """The opening's rectangle (zero thickness across the wall)."""
    buffer_low: tuple[float, float, float] | None
    buffer_high: tuple[float, float, float] | None

    @property
    def patch(self) -> str:
        """Return the patch name: on the opening (O1) or the buffer's far sides (O2)."""
        return (
            f"opening_{self.index}"
            if self.buffer_low is None
            else f"outside_{self.index}"
        )


def opening_geometry(room: Room) -> list[OpeningGeometry]:
    """Return the geometry of each open opening, with its O2 buffer if it has one."""
    shapes = []
    for index, opening in enumerate(room.openings):
        if opening.state != "open":
            continue
        edge = room.opening_edge(opening)
        if edge is None:
            continue
        a = room.footprint[edge]
        b = room.footprint[(edge + 1) % len(room.footprint)]
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        along = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        normal = (along[1], -along[0])
        probe = (
            opening.centre[0] + 0.05 * normal[0],
            opening.centre[1] + 0.05 * normal[1],
        )
        outward = (
            normal
            if not point_in_polygon(*probe, room.footprint)
            else (-normal[0], -normal[1])
        )
        half = opening.width_m() / 2
        x, y, z = opening.centre
        corners = [
            (x - along[0] * half, y - along[1] * half),
            (x + along[0] * half, y + along[1] * half),
        ]
        low = (
            min(c[0] for c in corners),
            min(c[1] for c in corners),
            z - opening.height_m() / 2,
        )
        high = (
            max(c[0] for c in corners),
            max(c[1] for c in corners),
            z + opening.height_m() / 2,
        )
        buffer_low = buffer_high = None
        if opening.resolved_model() == "O2":
            depth = opening.buffer_m or min(
                max(BUFFER_DOOR_HEIGHTS * opening.height_m(), BUFFER_MIN_M),
                BUFFER_MAX_M,
            )
            spread = half + min(depth / 2, BUFFER_MIN_M)
            points = [
                (
                    x + along[0] * s * spread + outward[0] * d,
                    y + along[1] * s * spread + outward[1] * d,
                )
                for s in (-1, 1)
                for d in (0, depth)
            ]
            buffer_low = (min(p[0] for p in points), min(p[1] for p in points), 0.0)
            buffer_high = (
                max(p[0] for p in points),
                max(p[1] for p in points),
                buffer_top_m(opening, room.height_m),
            )
        shapes.append(
            OpeningGeometry(
                index, opening, edge, along, outward, low, high, buffer_low, buffer_high
            )
        )
    return shapes


def buffer_top_m(opening: Opening, room_height_m: float) -> float:
    """Return the top of an O2 buffer: 1.5 door heights up, at most the room's.

    A buffer the full height of a tall room is an open-topped column of coarse
    roof-space cells beside the facade; its top corners diverged in the arrival
    hall (8 m) above a 3 m door (PR 14). Air through a door comes from near it.
    """
    top = opening.centre[2] + opening.height_m() / 2
    return min(room_height_m, max(BUFFER_DOOR_HEIGHTS * top, top + BUFFER_MIN_M))


def curtain_velocity(shape: OpeningGeometry) -> tuple[float, float, float]:
    """Return an air curtain's jet: down across the door, tilted outward."""
    curtain = shape.opening.air_curtain
    if curtain is None:
        return (0.0, 0.0, 0.0)
    angle = math.radians(curtain.angle_deg)
    out = curtain.speed_m_s * math.sin(angle)
    return (
        out * shape.outward[0],
        out * shape.outward[1],
        -curtain.speed_m_s * math.cos(angle),
    )
