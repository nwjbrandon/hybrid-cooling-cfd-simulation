"""CO2, age of air and moisture from people, as passive scalars (part 05, C24, C25).

Each is a `scalarTransport` function object carried by the solved flow, with
turbulent diffusion from the RANS model, nearly free next to the solve:

- **CO2**, ppm above outdoor: people give off 4.6 to 6.2 mL/s each [Persily17].
  Supply air carries the recirculated share: with an outdoor-air share f of the
  supply Q and generation G, a well-mixed room settles at C = G / (f Q), so the
  supply is (1 - f) C.
- **Age of air**, seconds since the air entered: a uniform source of 1 s/s,
  zero in the supply. Mean age over the room's nominal time constant V / Q is
  the air-change effectiveness.
- **Moisture**, g/kg above the supply: people give off 66 to 88 g/h each. The
  scenario's RH is taken as the occupied zone's mean, so local RH varies around
  it with the solved moisture and temperature.
"""

from typing import TYPE_CHECKING

from simulation.constants import AIR_DENSITY_KG_M3

if TYPE_CHECKING:
    from simulation.case.write_case import CasePlan

SCALARS = ("co2", "age", "h2o")


def supply_co2_ppm(plan: CasePlan) -> float:
    """Return the supply's CO2 above outdoor: the recirculated share of the room's."""
    flow = plan.loads.supply_flow_m3_s()
    generation = sum(p.co2_m3_s for p in plan.loads.people)
    fraction = plan.loads.outdoor_air_fraction
    if flow <= 0 or generation <= 0:
        return 0.0
    room = generation / (fraction * flow) * 1e6
    return (1 - fraction) * room


def scalar_functions(plan: CasePlan) -> dict:
    """Return the `scalarTransport` function objects for CO2, age and moisture."""
    people_zones = [
        (zone, load)
        for zone, heat in zip(plan.selection.heat, plan.loads.heat, strict=True)
        if heat.kind == "people"
        for load in plan.loads.people
        if load.name == heat.name
    ]
    co2_sources = {
        f"co2_{zone.name}": _zone_source(zone.name, "co2", load.co2_m3_s * 1e6)
        for zone, load in people_zones
        if load.co2_m3_s > 0
    }
    h2o_sources = {
        # g/s over rho: the source of a g/kg field per unit of air
        f"h2o_{zone.name}": _zone_source(
            zone.name, "h2o", load.moisture_kg_s * 1000 / AIR_DENSITY_KG_M3
        )
        for zone, load in people_zones
        if load.moisture_kg_s > 0
    }
    age_source = {
        "age_everywhere": {
            "type": "scalarSemiImplicitSource",
            "selectionMode": "all",
            "volumeMode": "specific",
            "sources": {"age": {"explicit": 1, "implicit": 0}},
        }
    }
    return {
        name: _transport(name, sources)
        for name, sources in (
            ("co2", co2_sources),
            ("age", age_source),
            ("h2o", h2o_sources),
        )
    }


def _zone_source(zone: str, field: str, value: float) -> dict:
    return {
        "type": "scalarSemiImplicitSource",
        "selectionMode": "cellZone",
        "cellZone": zone,
        "volumeMode": "absolute",
        "sources": {field: {"explicit": round(value, 10), "implicit": 0}},
    }


def _transport(field: str, sources: dict) -> dict:
    return {
        "type": "scalarTransport",
        "libs": ("solverFunctionObjects",),
        "field": field,
        "phi": "phi",
        "alphaD": 1,
        "alphaDt": 1,
        "schemesField": "T",
        "nCorr": 0,
        "writeControl": "writeTime",
        **({"fvOptions": sources} if sources else {}),
    }


def supply_value(plan: CasePlan, field: str) -> float:
    """Return a scalar's value in the supply air."""
    return supply_co2_ppm(plan) if field == "co2" else 0.0
