"""Resolve a room and a scenario into the flows and heat loads to simulate."""

from dataclasses import dataclass, field

from simulation.air_properties import SEA_LEVEL, AirProperties, air_at
from simulation.constants import AIR_CP_J_KG_K, AIR_DENSITY_KG_M3
from simulation.room import Room, Scenario, Vec3


@dataclass(frozen=True)
class SupplyLoad:
    """A diffuser with its scenario flow and temperature, and how it throws air."""

    name: str
    centre: Vec3
    size: Vec3
    flow_m3_s: float
    temperature_c: float
    throw: str = "straight"
    kind: str = "grille"
    effective_area_m2: float = 0.0
    effective_area_typical: bool = False
    discharge_angle_deg: float | None = None
    throw_m: float | None = None
    throw_constant: float | None = None


@dataclass(frozen=True)
class FanLoad:
    """A running fan, with the thrust and swirl it puts into the air."""

    name: str
    centre: Vec3
    diameter_m: float
    direction: Vec3
    flow_m3_s: float
    kind: str = "disc"
    thrust_n: float = 0.0
    swirl_n: float = 0.0
    calibrated: bool = False
    hub_fraction: float = 0.0
    body_size: Vec3 = (0.0, 0.0, 0.0)
    primary_flow_m3_s: float = 0.0


@dataclass(frozen=True)
class HeatLoad:
    """Heat given off by an object: part convected to the air, part radiant."""

    name: str
    kind: str
    centre: Vec3
    size: Vec3
    watts: float
    radiant_fraction: float = 0.0

    @property
    def convective_w(self) -> float:
        """Return the heat that goes straight into the air around the object."""
        return self.watts * (1 - self.radiant_fraction)

    @property
    def radiant_w(self) -> float:
        """Return the heat radiated to the room's surfaces."""
        return self.watts * self.radiant_fraction


@dataclass(frozen=True)
class PeopleLoad:
    """A group's people for air quality: CO2 and moisture they give off."""

    name: str
    centre: Vec3
    size: Vec3
    people: float
    co2_m3_s: float
    moisture_kg_s: float
    model: str
    posture: str
    crowd_drag: bool = False
    layout: tuple[tuple[float, float], ...] | None = None


@dataclass(frozen=True)
class WallLoad:
    """An external wall: its opaque and glazed parts, and the sun through it."""

    edge: int
    conductance_w_k: float
    solar_w: float
    opaque_w_k: float = 0.0
    glass_w_k: float = 0.0
    glass_band_m: tuple[float, float] = (0.0, 0.0)
    sun_altitude_deg: float = 30.0


@dataclass(frozen=True)
class OpeningLoad:
    """An open door or side: buoyancy exchange with outdoors (part 05)."""

    name: str
    width_m: float
    height_m: float
    kind: str
    outside_c: float | None = None
    """The air beyond when it isn't outdoors (a neighbouring space)."""

    def beyond_c(self, outdoor_c: float) -> float:
        """Return the temperature of the air beyond."""
        return outdoor_c if self.outside_c is None else self.outside_c


@dataclass(frozen=True)
class Loads:
    """Everything the energy balance and the CFD case need from a scenario."""

    supplies: list[SupplyLoad]
    fans: list[FanLoad]
    heat: list[HeatLoad]
    walls: list[WallLoad]
    outdoor_c: float
    rh_pct: float
    met: float
    clo: float
    people: list[PeopleLoad] = field(default_factory=list)
    outdoor_air_fraction: float = 1.0
    openings: list[OpeningLoad] = field(default_factory=list)
    ducts: dict | None = None
    """The duct network's result, when the room has one (`duct_flows`)."""
    air: AirProperties = SEA_LEVEL
    """The air's density, heat capacity, viscosity and expansion (cabins differ)."""
    sun: tuple[float, float, float] = (180.0, 60.0, 0.0)
    """Azimuth, altitude and direct beam (W/m²) on the glazing panels."""
    glazing_w: float = 0.0
    """The sun's beam through the glazing panels, W (traced in the CFD)."""

    def supply_flow_m3_s(self) -> float:
        """Return the total supply flow."""
        return sum(s.flow_m3_s for s in self.supplies)

    def internal_w(self) -> float:
        """Return the heat from people, lights, equipment and fans."""
        return sum(h.watts for h in self.heat)

    def envelope_w(self, room_c: float) -> float:
        """Return the heat through external walls and windows at a room temperature."""
        return sum(
            w.conductance_w_k * (self.outdoor_c - room_c) + w.solar_w
            for w in self.walls
        )


def resolve_loads(room: Room, scenario: Scenario) -> Loads:
    """Apply a scenario's totals to a room's objects.

    Supply flow, people, lights and equipment are spread over the room's objects in
    proportion to their own values. The first `fans_on` fans run, each at
    `fan_flow_m3_h`. With `target_room_c`, the supply temperature is solved for it
    (`solve_target`).
    """
    if scenario.target_room_c is not None:
        scenario = solve_target(room, scenario)
    room = room.for_scenario(scenario)
    # Gaspers keep their own design flow; the scenario's flow is the main supply.
    main = [s.flow_m3_h for s in room.supplies if not s.gasper]
    main_scale = iter(_scale(scenario.supply_flow_m3_h, main))
    supply_scale = [1.0 if s.gasper else next(main_scale) for s in room.supplies]
    ducts = None
    if room.duct_networks():
        # The network, not design shares, splits the fan's air (part 04).
        ducts = duct_flows(room, scenario)
        supply_scale = [
            ducts["terminals"][s.name]["flow_m3_h"] / s.flow_m3_h for s in room.supplies
        ]
    # Each diffuser keeps its own temperature; the scenario moves them all by the
    # same amount (C72): the first diffuser's temperature is the scenario's.
    shift = scenario.supply_c - room.supply_temperature_c(room.supplies[0])
    supplies = []
    for s, scale in zip(room.supplies, supply_scale, strict=True):
        area, typical = s.effective_area(room.height_m)
        supplies.append(
            SupplyLoad(
                name=s.name,
                centre=s.centre,
                size=s.size,
                flow_m3_s=scale * s.flow_m3_h / 3600,
                temperature_c=room.supply_temperature_c(s) + shift,
                throw=s.throw if s.centre[2] >= room.height_m - 1e-6 else "straight",
                kind=s.resolved_kind(room.height_m),
                effective_area_m2=area,
                effective_area_typical=typical,
                discharge_angle_deg=s.discharge_angle_deg,
                throw_m=s.throw_m,
                throw_constant=s.throw_constant,
            )
        )
    fans = []
    for f in room.fans[: scenario.fans_on]:
        speed = f.speed(scenario.fan_speed)
        flow = scenario.fan_flow_m3_h / 3600
        if speed is None and flow <= 0:
            continue
        disc = 3.141592653589793 * f.diameter_m**2 / 4
        fans.append(
            FanLoad(
                name=f.name,
                centre=f.centre,
                diameter_m=f.diameter_m,
                direction=_unit(
                    tuple(-c for c in f.direction)  # type: ignore[arg-type]
                    if speed and speed.reverse
                    else f.direction
                ),
                flow_m3_s=flow,
                kind=f.kind,
                thrust_n=speed.thrust_n if speed else 1.2 * flow**2 / disc,
                swirl_n=speed.swirl_n if speed else 0.0,
                calibrated=speed is not None,
                hub_fraction=f.hub_fraction if f.kind in ("ceiling", "hvls") else 0.0,
                body_size=f.size,
                primary_flow_m3_s=f.primary_flow_m3_h / 3600,
            )
        )
    heat = [
        *_spread(
            "people",
            [
                (p.name, p.centre, p.size, p.people(), p.radiant_share())
                for p in room.people
            ],
            scenario.people,
            scenario.watts_per_person,
        ),
        *_spread(
            "lights",
            [
                (h.name, h.centre, h.size, h.watts, h.radiant_share())
                for h in room.heat_sources
                if h.kind == "lights"
            ],
            scenario.lights_w,
        ),
        *_spread(
            "equipment",
            [
                (h.name, h.centre, h.size, h.watts, h.radiant_share())
                for h in room.heat_sources
                if h.kind == "equipment"
            ],
            scenario.equipment_w,
        ),
        *(
            HeatLoad(
                name=f"{f.name} motor",
                kind="fan",
                centre=f.centre,
                size=(f.diameter_m, f.diameter_m, f.diameter_m),
                watts=_fan_power(f, scenario),
            )
            for f in room.fans[: scenario.fans_on]
            if (scenario.fan_flow_m3_h > 0 or f.speeds) and _fan_power(f, scenario) > 0
        ),
    ]
    walls = []
    for wall in room.external_walls:
        area = room.edge_length_m(wall.edge) * room.height_m
        glass = area * wall.window_fraction
        opaque_ua = (area - glass) * moving_u(wall.u_value, scenario.speed_kmh)
        glass_ua = glass * moving_u(wall.window_u_value, scenario.speed_kmh)
        band = wall.window_fraction * room.height_m
        sill = min(wall.sill_m, room.height_m - band)
        walls.append(
            WallLoad(
                edge=wall.edge,
                conductance_w_k=opaque_ua + glass_ua,
                solar_w=wall.solar_w,
                opaque_w_k=opaque_ua,
                glass_w_k=glass_ua,
                glass_band_m=(sill, sill + band),
                sun_altitude_deg=wall.sun_altitude_deg,
            )
        )
    base_people = sum(p.people() for p in room.people)
    share = scenario.people / base_people if base_people else 0.0
    people = [
        PeopleLoad(
            name=p.name,
            centre=p.centre,
            size=p.size,
            people=p.people() * share,
            co2_m3_s=p.people() * share * p.co2_rate_l_s() / 1000,
            moisture_kg_s=p.people() * share * p.moisture_rate_g_h() / 3.6e6,
            model=p.model,
            posture=p.posture,
            crowd_drag=p.crowd_drag,
            layout=tuple(tuple(xy) for xy in p.layout) if p.layout else None,
        )
        for p in room.people
    ]
    return Loads(
        supplies=supplies,
        people=people,
        outdoor_air_fraction=scenario.outdoor_air_fraction,
        ducts=ducts,
        openings=[
            OpeningLoad(o.name, o.width_m(), o.height_m(), o.kind, o.outside_c)
            for o in room.openings
            if o.state == "open"
        ],
        fans=fans,
        heat=[h for h in heat if h.watts > 0],
        walls=walls,
        outdoor_c=scenario.outdoor_c,
        rh_pct=scenario.rh_pct,
        met=scenario.met,
        clo=scenario.clo,
        air=air_at(scenario.cabin_pressure_kpa, CABIN_REFERENCE_C),
        sun=(scenario.sun_azimuth_deg, scenario.sun_altitude_deg, scenario.sun_w_m2),
        glazing_w=_glazing_w(room, scenario),
    )


OUTSIDE_RESISTANCE_M2K_W = 0.04
"""The outside surface resistance a wall's U-value includes (ISO 6946's R_se)."""


def outside_h_w_m2k(speed_kmh: float) -> float:
    """Return the outside surface coefficient of a moving vehicle, W/m²K.

    The McAdams form 5.7 + 3.8 V (V in m/s): about 5.7 parked and 59 at 50 km/h
    (part 15; the form and its constants are to verify).
    """
    return 5.7 + 3.8 * speed_kmh / 3.6


def moving_u(u_value: float, speed_kmh: float | None) -> float:
    """Return a wall's U-value with its outside film at the vehicle's speed."""
    if speed_kmh is None:
        return u_value
    inside = 1 / u_value - OUTSIDE_RESISTANCE_M2K_W
    return 1 / (inside + 1 / outside_h_w_m2k(speed_kmh))


def _glazing_w(room: Room, scenario: Scenario) -> float:
    """Return the sun's beam through the room's glazing panels, W."""
    if not room.glazing or scenario.sun_w_m2 <= 0:
        return 0.0
    from simulation.solar import sun_direction, transmitted_w

    beam = sun_direction(scenario.sun_azimuth_deg, scenario.sun_altitude_deg)
    # A panel only lets the beam in from outside; which side that is the CFD's
    # trace knows (it needs the cells); here every panel facing the sun counts.
    return sum(transmitted_w(p, beam, scenario.sun_w_m2) for p in room.glazing)


CABIN_REFERENCE_C = 22.0
"""Cabin air properties are taken at 22 °C: 5 K either way moves the density 1.7 %."""


def _fan_power(fan, scenario: Scenario) -> float:
    speed = fan.speed(scenario.fan_speed)
    return speed.power_w if speed and speed.power_w is not None else fan.power_w


def _scale(total: float, values: list[float]) -> list[float]:
    base = sum(values)
    if base > 0:
        return [total / base] * len(values)
    return [0.0] * len(values)


def _spread(
    kind: str,
    items: list[tuple[str, Vec3, Vec3, float, float]],
    total: float,
    multiplier: float = 1.0,
) -> list[HeatLoad]:
    if not items:
        return []
    base = sum(item[3] for item in items)
    shares = (
        [item[3] / base for item in items]
        if base > 0
        else [1 / len(items)] * len(items)
    )
    return [
        HeatLoad(name, kind, centre, size, total * share * multiplier, radiant)
        for (name, centre, size, _, radiant), share in zip(items, shares, strict=True)
    ]


def _unit(vector: Vec3) -> Vec3:
    length = sum(c * c for c in vector) ** 0.5
    if length == 0:
        raise ValueError("fan direction can't be zero")
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def return_flows(room: Room, supply_m3_s: float) -> list[float | None]:
    """Return each grille's design flow, or None for the pressure reference.

    Flows share the total supply in proportion to each grille's `flow_m3_h`, or
    its face area if any grille has no `flow_m3_h`; the grille with the largest
    share is the reference and takes whatever the others don't. A room with one
    grille has only the reference. With an open door or side, the opening is the
    pressure reference and every grille takes its design flow (part 05), so the
    room is balanced and the opening carries only what buoyancy drives.
    """
    returns = room.returns
    opened = any(o.state == "open" for o in room.openings)
    if len(returns) == 1:
        return [supply_m3_s if opened else None]
    if all(r.flow_m3_h for r in returns):
        weights = [float(r.flow_m3_h or 0) for r in returns]
    else:
        weights = [_face_area(r.size) for r in returns]
    total = sum(weights) or 1.0
    reference = max(range(len(returns)), key=lambda i: weights[i])
    return [
        None if i == reference and not opened else supply_m3_s * w / total
        for i, w in enumerate(weights)
    ]


def _face_area(size: Vec3) -> float:
    sides = sorted(size, reverse=True)
    return max(sides[0] * sides[1], 1e-6)


def solve_target(room: Room, scenario: Scenario) -> Scenario:
    """Return the scenario with the supply temperature that gives `target_room_c`.

    The flow is held. At the target, the well-mixed heat balance is linear in
    the supply temperature: rho cp Q (T_target - T_supply) equals the internal
    gains, the envelope and the doors' exchange at T_target (part 09). Every
    diffuser moves by the same amount; the result is held within the scenario's
    5 to 30 °C range, so a target out of reach comes out warmer or cooler.
    """
    from simulation.openings import buoyancy_exchange_m3_s

    target = scenario.target_room_c
    base = scenario.model_copy(update={"target_room_c": None})
    loads = resolve_loads(room, base)
    flow = loads.supply_flow_m3_s()
    if target is None or flow <= 0:
        return base
    rho_cp = AIR_DENSITY_KG_M3 * AIR_CP_J_KG_K
    doors = sum(
        buoyancy_exchange_m3_s(
            o.width_m, o.height_m, target, o.beyond_c(loads.outdoor_c)
        )
        * (o.beyond_c(loads.outdoor_c) - target)
        for o in loads.openings
    )
    gains = (
        loads.internal_w() + loads.envelope_w(target) + rho_cp * doors + loads.glazing_w
    )
    mean_supply = sum(s.flow_m3_s * s.temperature_c for s in loads.supplies) / flow
    needed = target - gains / (rho_cp * flow)
    supply_c = min(max(base.supply_c + needed - mean_supply, 5.0), 30.0)
    return scenario.model_copy(update={"supply_c": round(supply_c, 3)})


def duct_flows(room: Room, scenario: Scenario) -> dict:
    """Return each diffuser's flow from the room's duct networks, against its design.

    Each network's fan (one per system) delivers its design share of the
    scenario's total supply, or follows its curve if the network gives one. A
    diffuser under 80 % of its design share is flagged, as is a duct faster than
    5 m/s (noise) [MED]. Supplies on no network keep their design flow.
    """
    from simulation.duct_network import LOW_SHARE, solve

    total_design = sum(s.flow_m3_h for s in room.supplies)
    scale = scenario.supply_flow_m3_h / total_design
    terminals = {
        s.name: {
            "flow_m3_h": round(scale * s.flow_m3_h, 1),
            "design_m3_h": round(scale * s.flow_m3_h, 1),
            "share": 1.0,
        }
        for s in room.supplies
    }
    warnings: list[str] = []
    systems = {}
    for name, network, supplies in room.duct_networks():
        design_total = scale * sum(s.flow_m3_h for s in supplies)
        curve = network.fan_curve is not None
        result = solve(network, None if curve else design_total / 3600)
        total = sum(result.terminal_m3_s.values()) * 3600
        prefix = f"{name}: " if name else ""
        warnings += [prefix + w for w in result.warnings]
        for supply in supplies:
            flow = result.terminal_m3_s[supply.name] * 3600
            design = supply.flow_m3_h / sum(s.flow_m3_h for s in supplies) * total
            share = flow / design if design else 1.0
            terminals[supply.name] = {
                "flow_m3_h": round(flow, 1),
                "design_m3_h": round(design, 1),
                "share": round(share, 3),
            }
            if share < LOW_SHARE:
                warnings.append(
                    f"{supply.name} gets {100 * share:.0f} % of its design flow "
                    "(dampers or duct sizes needed)"
                )
        systems[name or "ducts"] = {
            "fan_pa": round(float(result.fan_pa), 1),
            "max_speed_m_s": round(float(result.max_speed_m_s), 2),
            "total_m3_h": round(total, 1),
        }
    return {
        "terminals": terminals,
        "systems": systems,
        "fan_pa": max(v["fan_pa"] for v in systems.values()),
        "max_speed_m_s": max(v["max_speed_m_s"] for v in systems.values()),
        "total_m3_h": round(sum(t["flow_m3_h"] for t in terminals.values()), 1),
        "warnings": warnings,
    }
