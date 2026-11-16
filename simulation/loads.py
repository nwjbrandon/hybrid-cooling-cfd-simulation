"""Resolve a room and a scenario into the flows and heat loads to simulate."""

from dataclasses import dataclass

from simulation.room import Room, Scenario, Vec3


@dataclass(frozen=True)
class SupplyLoad:
    """A diffuser with its scenario flow and temperature."""

    name: str
    centre: Vec3
    size: Vec3
    flow_m3_s: float
    temperature_c: float
    throw: str = "straight"


@dataclass(frozen=True)
class FanLoad:
    """A running fan."""

    name: str
    centre: Vec3
    diameter_m: float
    direction: Vec3
    flow_m3_s: float


@dataclass(frozen=True)
class HeatLoad:
    """Heat given off into a box of air."""

    name: str
    kind: str
    centre: Vec3
    size: Vec3
    watts: float


@dataclass(frozen=True)
class WallLoad:
    """An external wall's conductance and solar gain."""

    edge: int
    conductance_w_k: float
    solar_w: float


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
    `fan_flow_m3_h`.
    """
    supply_scale = _scale(
        scenario.supply_flow_m3_h, [s.flow_m3_h for s in room.supplies]
    )
    supplies = [
        SupplyLoad(
            name=s.name,
            centre=s.centre,
            size=s.size,
            flow_m3_s=scale * s.flow_m3_h / 3600,
            temperature_c=scenario.supply_c,
            throw=s.throw if s.centre[2] >= room.height_m - 1e-6 else "straight",
        )
        for s, scale in zip(room.supplies, supply_scale, strict=True)
    ]
    fans = [
        FanLoad(
            name=f.name,
            centre=f.centre,
            diameter_m=f.diameter_m,
            direction=_unit(f.direction),
            flow_m3_s=scenario.fan_flow_m3_h / 3600,
        )
        for f in room.fans[: scenario.fans_on]
        if scenario.fan_flow_m3_h > 0
    ]
    heat = [
        *_spread(
            "people",
            [(p.name, p.centre, p.size, p.count) for p in room.people],
            scenario.people,
            scenario.watts_per_person,
        ),
        *_spread(
            "lights",
            [
                (h.name, h.centre, h.size, h.watts)
                for h in room.heat_sources
                if h.kind == "lights"
            ],
            scenario.lights_w,
        ),
        *_spread(
            "equipment",
            [
                (h.name, h.centre, h.size, h.watts)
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
                watts=f.power_w,
            )
            for f in room.fans[: scenario.fans_on]
            if scenario.fan_flow_m3_h > 0 and f.power_w > 0
        ),
    ]
    walls = []
    for wall in room.external_walls:
        area = room.edge_length_m(wall.edge) * room.height_m
        glass = area * wall.window_fraction
        conductance = (area - glass) * wall.u_value + glass * wall.window_u_value
        walls.append(WallLoad(wall.edge, conductance, wall.solar_w))
    return Loads(
        supplies=supplies,
        fans=fans,
        heat=[h for h in heat if h.watts > 0],
        walls=walls,
        outdoor_c=scenario.outdoor_c,
        rh_pct=scenario.rh_pct,
        met=scenario.met,
        clo=scenario.clo,
    )


def _scale(total: float, values: list[float]) -> list[float]:
    base = sum(values)
    if base > 0:
        return [total / base] * len(values)
    return [0.0] * len(values)


def _spread(
    kind: str,
    items: list[tuple[str, Vec3, Vec3, float]],
    total: float,
    multiplier: float = 1.0,
) -> list[HeatLoad]:
    if not items:
        return []
    base = sum(value for *_, value in items)
    shares = (
        [value / base for *_, value in items]
        if base > 0
        else [1 / len(items)] * len(items)
    )
    return [
        HeatLoad(name, kind, centre, size, total * share * multiplier)
        for (name, centre, size, _), share in zip(items, shares, strict=True)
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
    grille has only the reference.
    """
    returns = room.returns
    if len(returns) == 1:
        return [None]
    if all(r.flow_m3_h for r in returns):
        weights = [float(r.flow_m3_h or 0) for r in returns]
    else:
        weights = [_face_area(r.size) for r in returns]
    total = sum(weights) or 1.0
    reference = max(range(len(returns)), key=lambda i: weights[i])
    return [
        None if i == reference else supply_m3_s * w / total
        for i, w in enumerate(weights)
    ]


def _face_area(size: Vec3) -> float:
    sides = sorted(size, reverse=True)
    return max(sides[0] * sides[1], 1e-6)
