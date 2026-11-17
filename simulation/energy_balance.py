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
    # Open doors exchange Q = (C_d / 3) W sqrt(g' H^3) each way with the air
    # beyond (outdoors or a neighbour), which grows with the square root of the
    # difference: solved by fixed-point iteration.
    exchange = 0.0
    for _ in range(INFILTRATION_ITERATIONS if loads.openings else 0):
        flows = _exchanges(loads, room_c)
        exchange = sum(q for q, _ in flows)
        infiltration = AIR_DENSITY_KG_M3 * AIR_CP_J_KG_K * exchange
        brought = AIR_DENSITY_KG_M3 * AIR_CP_J_KG_K * sum(q * t for q, t in flows)
        updated = (
            removal * supply_c
            + conductance * loads.outdoor_c
            + brought
            + internal
            + solar
        ) / (removal + conductance + infiltration)
        if abs(updated - room_c) < 1e-4:
            room_c = updated
            break
        room_c = 0.5 * (room_c + updated)
    infiltration_w = _door_gain_w(loads, room_c)
    capacity = removal * (TARGET_ROOM_C - supply_c)
    load_at_target = (
        internal + loads.envelope_w(TARGET_ROOM_C) + _door_gain_w(loads, TARGET_ROOM_C)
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


def _exchanges(loads: Loads, room_c: float) -> list[tuple[float, float]]:
    """Return each open door's buoyancy exchange and the temperature beyond it."""
    flows = []
    for o in loads.openings:
        beyond = o.beyond_c(loads.outdoor_c)
        flows.append(
            (buoyancy_exchange_m3_s(o.width_m, o.height_m, room_c, beyond), beyond)
        )
    return flows


def _door_gain_w(loads: Loads, room_c: float) -> float:
    """Return the heat the doors' exchange brings in at a room temperature."""
    rho_cp = AIR_DENSITY_KG_M3 * AIR_CP_J_KG_K
    return rho_cp * sum(q * (t - room_c) for q, t in _exchanges(loads, room_c))
