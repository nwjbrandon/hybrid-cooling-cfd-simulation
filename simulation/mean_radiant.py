"""Estimate the mean radiant temperature from the room's surfaces."""

from simulation.constants import INSIDE_SURFACE_W_M2K
from simulation.room import Room


def mean_radiant_c(room: Room, outdoor_c: float, air_c: float) -> float:
    """Return the area-weighted mean temperature of the room's surfaces.

    Internal surfaces sit at the air temperature. An external wall or window's
    inside surface sits between the air and outdoors, by the share of its
    resistance on the inside: `air + U / h_i · (outdoor - air)`. Weighting by area
    instead of view factor is a simplification that suits the room-average PMV.
    """
    floor = room.floor_area_m2()
    walls = room.perimeter_m() * room.height_m
    total = 2 * floor + walls
    excess = 0.0
    for wall in room.external_walls:
        area = room.edge_length_m(wall.edge) * room.height_m
        glass = area * wall.window_fraction
        parts = ((area - glass, wall.u_value), (glass, wall.window_u_value))
        for part, u_value in parts:
            excess += part * u_value / INSIDE_SURFACE_W_M2K * (outdoor_c - air_c)
    return air_c + excess / total
