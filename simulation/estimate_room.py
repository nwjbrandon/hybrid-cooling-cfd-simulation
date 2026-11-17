"""Give an instant comfort estimate for a room and scenario, without CFD."""

from dataclasses import dataclass

from simulation.constants import STILL_AIR_M_S, TARGET_ROOM_C, TYPICAL_FAN_ZONE_M_S
from simulation.energy_balance import zone_energy_balance
from simulation.loads import resolve_loads
from simulation.mean_radiant import mean_radiant_c
from simulation.room import Room, Scenario
from simulation.room_comfort import room_comfort


@dataclass(frozen=True)
class RoomEstimate:
    """A well-mixed estimate of a room's temperature and comfort."""

    room_c: float
    supply_c: float
    radiant_c: float
    gains_w: dict[str, float]
    capacity_w: float
    spare_w: float
    pmv_still: float
    pmv_fans: float | None
    verdict: str
    ducts: dict | None = None
    """Flow per diffuser from the duct network, fan pressure, warnings."""


def estimate_room(room: Room, scenario: Scenario) -> RoomEstimate:
    """Return the room's mixed temperature and PMV at still air and near fans."""
    loads = resolve_loads(room, scenario)
    zone = zone_energy_balance(loads)
    radiant = mean_radiant_c(room, scenario.outdoor_c, zone.room_c)
    speeds = [STILL_AIR_M_S] + ([TYPICAL_FAN_ZONE_M_S] if loads.fans else [])
    comfort = room_comfort(
        [zone.room_c] * len(speeds),
        radiant,
        speeds,
        scenario.rh_pct,
        scenario.met,
        scenario.clo,
    )
    pmv_still = float(comfort.pmv_adjusted[0])
    pmv_fans = float(comfort.pmv_adjusted[1]) if loads.fans else None
    gains = {kind: 0.0 for kind in ("people", "lights", "equipment", "fan")}
    for heat in loads.heat:
        gains[heat.kind] += heat.watts
    gains["envelope"] = zone.envelope_w
    if loads.openings:
        gains["doors"] = zone.infiltration_w
    return RoomEstimate(
        room_c=zone.room_c,
        supply_c=zone.supply_c,
        radiant_c=radiant,
        gains_w=gains,
        capacity_w=zone.capacity_w,
        spare_w=zone.spare_w,
        pmv_still=pmv_still,
        pmv_fans=pmv_fans,
        verdict=_verdict(zone.room_c, pmv_fans if pmv_fans is not None else pmv_still),
        ducts=loads.ducts,
    )


def _verdict(room_c: float, pmv: float) -> str:
    if room_c > TARGET_ROOM_C:
        return f"Too warm: the supply can't hold {TARGET_ROOM_C:g} °C"
    if pmv < -1:
        return "Too cool: reduce the supply air"
    if pmv < -0.5:
        return "Cool: the supply air could be reduced"
    if pmv > 1:
        return "Too warm for comfort"
    if pmv > 0.5:
        return "Slightly warm"
    return "Comfortable"
