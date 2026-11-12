"""Estimate a well-mixed room's temperature from a steady heat balance."""

from dataclasses import dataclass

from simulation.constants import AIR_CP_J_KG_K, AIR_DENSITY_KG_M3, TARGET_ROOM_C
from simulation.loads import Loads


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
    capacity = removal * (TARGET_ROOM_C - supply_c)
    load_at_target = internal + loads.envelope_w(TARGET_ROOM_C)
    return ZoneEstimate(
        room_c=room_c,
        supply_c=supply_c,
        internal_w=internal,
        envelope_w=loads.envelope_w(room_c),
        removal_w_k=removal,
        capacity_w=capacity,
        spare_w=capacity - load_at_target,
    )
