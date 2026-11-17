"""Estimate a well-mixed room's temperature from a steady heat balance."""

from dataclasses import dataclass

from simulation.constants import AIR_CP_J_KG_K, AIR_DENSITY_KG_M3, TARGET_ROOM_C
from simulation.loads import Loads
from simulation.openings import buoyancy_exchange_m3_s

INFILTRATION_ITERATIONS = 30


@dataclass(frozen=True)
class ZoneEstimate:
    """The heat balance of a well-mixed room."""

    room_c: float
    supply_c: float
    internal_w: float
    envelope_w: float
    removal_w_k: float
    capacity_w: float
    spare_w: float
    infiltration_m3_s: float = 0.0
    """Air exchanged each way through open doors and sides, by buoyancy."""
    infiltration_w: float = 0.0
    """Heat that exchange brings in."""


def zone_energy_balance(loads: Loads) -> ZoneEstimate:
    """Return the steady temperature of a well-mixed room.

    The supply air leaves at room temperature, so the heat it removes is
    `density · cp · flow · (room - supply)`. Setting that equal to the internal
    gains plus the envelope gain `G · (outdoor - room) + solar` gives the room
    temperature directly.

    Raises:
        ValueError: There is no supply air and no envelope to lose heat through.
    """
    flow = loads.supply_flow_m3_s()
    removal = AIR_DENSITY_KG_M3 * AIR_CP_J_KG_K * flow
    supply_c = (
        sum(s.flow_m3_s * s.temperature_c for s in loads.supplies) / flow
        if flow > 0
        else loads.outdoor_c
    )
    conductance = sum(w.conductance_w_k for w in loads.walls)
    solar = sum(w.solar_w for w in loads.walls)
    internal = loads.internal_w()
    if removal + conductance == 0:
        raise ValueError("No supply air: the room has nothing to cool it")
    room_c = (removal * supply_c + conductance * loads.outdoor_c + internal + solar) / (
        removal + conductance
    )
    # Open doors exchange Q = (C_d / 3) W sqrt(g' H^3) each way, which grows with
    # the square root of the difference: solved by fixed-point iteration.
    exchange = 0.0
    for _ in range(INFILTRATION_ITERATIONS if loads.openings else 0):
        exchange = _infiltration_m3_s(loads, room_c)
        infiltration = AIR_DENSITY_KG_M3 * AIR_CP_J_KG_K * exchange
        updated = (
            removal * supply_c
            + (conductance + infiltration) * loads.outdoor_c
            + internal
            + solar
        ) / (removal + conductance + infiltration)
        if abs(updated - room_c) < 1e-4:
            room_c = updated
            break
        room_c = 0.5 * (room_c + updated)
    infiltration_w = (
        AIR_DENSITY_KG_M3 * AIR_CP_J_KG_K * exchange * (loads.outdoor_c - room_c)
    )
    capacity = removal * (TARGET_ROOM_C - supply_c)
    load_at_target = (
        internal
        + loads.envelope_w(TARGET_ROOM_C)
        + AIR_DENSITY_KG_M3
        * AIR_CP_J_KG_K
        * _infiltration_m3_s(loads, TARGET_ROOM_C)
        * (loads.outdoor_c - TARGET_ROOM_C)
    )
    return ZoneEstimate(
        room_c=room_c,
        supply_c=supply_c,
        internal_w=internal,
        envelope_w=loads.envelope_w(room_c),
        removal_w_k=removal,
        capacity_w=capacity,
        spare_w=capacity - load_at_target,
        infiltration_m3_s=exchange,
        infiltration_w=infiltration_w,
    )


def _infiltration_m3_s(loads: Loads, room_c: float) -> float:
    """Return the buoyancy exchange through every open door and side."""
    return sum(
        buoyancy_exchange_m3_s(o.width_m, o.height_m, room_c, loads.outdoor_c)
        for o in loads.openings
    )
