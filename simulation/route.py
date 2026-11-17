"""A bus or train along its route: the car's air at every stop (part 15, C104).

A route is a list of stops, each with its dwell, the platform's air (an
underground platform behind screen doors about 25 °C, an elevated one open to
30-34 °C air [MOT24], a kerb) and the time to the next. The car is one
well-mixed air volume: its supply (temperature, flow and fresh-air share),
people, lights, envelope and sun from the vehicle's room file, and at each stop
the open doors exchange air with the platform at the door formula's rate,
`(C_d/3) W sqrt(g' H^3)` each way [LaneSerff87]. It is solved in time through
the whole route in a few milliseconds.

The car's seats, panels and floor are left out (air only), so the air swings
faster than it would; the swing is the upper bound, and a door-cycle CFD run
(`simulation.case.transient_doors`) of one stop shows the detail.

    python -m simulation.route city-bus rooms/routes/bus-sample.yaml
"""

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from ruamel.yaml import YAML
from scipy.integrate import solve_ivp

from simulation.checks import VEHICLE_BAND_K, VEHICLE_NEUTRAL_C
from simulation.loads import resolve_loads
from simulation.openings import buoyancy_exchange_m3_s
from simulation.room import Room, Scenario, polygon_area

PLATFORM_C = {"underground": 25.0, "elevated": 32.0}
"""Typical platform air when a stop gives none: behind screen doors, and open air
[MOT24]."""


@dataclass(frozen=True)
class Stop:
    """A stop: how long the doors are open, the air outside them, the run after."""

    name: str
    dwell_s: float
    platform_c: float
    travel_s: float
    platform_co2_ppm: float = 420.0
    doors: tuple[str, ...] | None = None
    """Which doors open (all the vehicle's when not given)."""


@dataclass
class RouteResult:
    """The car's air against time and at each stop."""

    times_s: list[float]
    air_c: list[float]
    co2_ppm: list[float]
    stops: list[dict] = field(default_factory=list)
    minutes_over_band: float = 0.0
    """Minutes the air is warmer than the neutral temperature plus the band."""


def read_route(path: Path) -> tuple[str, list[Stop]]:
    """Return a route file's name and stops.

    Raises:
        ValueError: A stop lacks its dwell or travel time, or its platform air.
    """
    data = YAML(typ="safe").load(path.read_text())
    stops = []
    for item in data["stops"]:
        platform = item.get("platform_c", PLATFORM_C.get(item.get("platform", "")))
        if platform is None or "dwell_s" not in item or "travel_s" not in item:
            raise ValueError(
                f"stop {item.get('name')}: needs dwell_s, travel_s, platform"
            )
        stops.append(
            Stop(
                name=item["name"],
                dwell_s=float(item["dwell_s"]),
                platform_c=float(platform),
                travel_s=float(item["travel_s"]),
                platform_co2_ppm=float(item.get("platform_co2_ppm", 420.0)),
                doors=tuple(item["doors"]) if item.get("doors") else None,
            )
        )
    return data.get("name", path.stem), stops


def air_volume_m3(room: Room) -> float:
    """Return the vehicle's air volume: section times length, or plan x height."""
    if room.section is not None:
        xs = [p[0] for p in room.footprint]
        return polygon_area(room.section) * (max(xs) - min(xs))
    return room.floor_area_m2() * room.height_m


def ride(
    room: Room, scenario: Scenario, stops: list[Stop], start_c: float | None = None
):
    """Return the car's air along the route, starting at the first stop's arrival."""
    loads = resolve_loads(room, scenario.model_copy(update={"door_states": {}}))
    rho_cp = loads.air.rho_cp
    volume = air_volume_m3(room)
    flow = loads.supply_flow_m3_s()
    supply_c = (
        sum(s.flow_m3_s * s.temperature_c for s in loads.supplies) / flow
        if flow
        else 0.0
    )
    fresh = loads.outdoor_air_fraction
    gains = loads.internal_w() + sum(w.solar_w for w in loads.walls)
    ua = sum(w.conductance_w_k for w in loads.walls)
    co2_source = sum(p.co2_m3_s for p in loads.people) * 1e6
    outdoor_co2 = scenario.outdoor_co2_ppm
    doors = {o.name: o for o in room.openings if o.kind != "transfer_grille"}

    def rates(_: float, state: np.ndarray, stop: Stop | None) -> np.ndarray:
        t, c = state
        heat = gains + ua * (loads.outdoor_c - t) + rho_cp * flow * (supply_c - t)
        dilution = co2_source - flow * fresh * c
        if stop is not None:
            names = stop.doors if stop.doors is not None else tuple(doors)
            exchange = sum(
                buoyancy_exchange_m3_s(
                    doors[n].width_m(), doors[n].height_m(), t, stop.platform_c
                )
                for n in names
            )
            heat += rho_cp * exchange * (stop.platform_c - t)
            dilution += exchange * ((stop.platform_co2_ppm - outdoor_co2) - c)
        return np.array([heat / (rho_cp * volume), dilution / volume])

    steady_c = (gains + ua * loads.outdoor_c + rho_cp * flow * supply_c) / (
        ua + rho_cp * flow
    )
    state = np.array(
        [steady_c if start_c is None else start_c, co2_source / (flow * fresh)]
    )
    times, temps, co2 = [0.0], [state[0]], [state[1]]
    now = 0.0
    summary = []
    for stop in stops:
        for duration, at in ((stop.dwell_s, stop), (stop.travel_s, None)):
            if duration <= 0:
                continue
            span = (now, now + duration)
            solution = solve_ivp(
                rates,
                span,
                state,
                args=(at,),
                max_step=max(duration / 50, 0.5),
                rtol=1e-6,
                atol=1e-6,
            )
            times += solution.t[1:].tolist()
            temps += solution.y[0, 1:].tolist()
            co2 += solution.y[1, 1:].tolist()
            state = solution.y[:, -1]
            if at is not None:
                summary.append(
                    {
                        "stop": stop.name,
                        "platform_c": stop.platform_c,
                        "air_at_departure_c": round(float(state[0]), 2),
                        "co2_ppm": round(float(state[1] + outdoor_co2)),
                    }
                )
            now += duration
    t = np.array(times)
    air = np.array(temps)
    over = air > VEHICLE_NEUTRAL_C + VEHICLE_BAND_K
    minutes = float(np.trapezoid(over.astype(float), t)) / 60 if len(t) > 1 else 0.0
    return RouteResult(
        times_s=[round(x, 2) for x in times],
        air_c=[round(x, 3) for x in temps],
        co2_ppm=[round(x + outdoor_co2, 1) for x in co2],
        stops=summary,
        minutes_over_band=round(minutes, 2),
    )


def main(argv: list[str] | None = None) -> int:
    """Ride a vehicle along a route and print each stop."""
    from simulation.rooms import find_resolved

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vehicle", help="A room id: city-bus, mrt-car")
    parser.add_argument("route", type=Path)
    parser.add_argument("--scenario")
    args = parser.parse_args(argv)
    resolved = find_resolved(args.vehicle)
    scenario = (
        resolved.find_scenario(args.scenario).scenario
        if args.scenario
        else resolved.scenario
    )
    name, stops = read_route(args.route)
    result = ride(resolved.room, scenario, stops)
    print(
        json.dumps(
            {
                "route": name,
                "stops": result.stops,
                "air_range_c": [
                    round(min(result.air_c), 2),
                    round(max(result.air_c), 2),
                ],
                "co2_max_ppm": round(max(result.co2_ppm)),
                "minutes_over_neutral_band": result.minutes_over_band,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
