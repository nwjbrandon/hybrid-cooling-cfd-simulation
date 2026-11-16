"""Define a room, its cooling devices and heat sources, and the what-if scenario.

Coordinates are metres with the origin at a footprint corner, x and y on the floor
and z up. Every object is a box given by its centre and size.
"""

from typing import Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

Vec3 = tuple[float, float, float]
Point = tuple[float, float]


class Placed(BaseModel):
    """An object with a name, a centre and a size."""

    name: str
    centre: Vec3
    size: Vec3 = Field(description="Extent in x, y, z; 0 for a face on a surface")

    @field_validator("size")
    @classmethod
    def _non_negative(cls, size: Vec3) -> Vec3:
        if min(size) < 0:
            raise ValueError("size can't be negative")
        return size

    def bounds(self) -> tuple[Vec3, Vec3]:
        """Return the box's min and max corners."""
        low = tuple(c - s / 2 for c, s in zip(self.centre, self.size, strict=True))
        high = tuple(c + s / 2 for c, s in zip(self.centre, self.size, strict=True))
        return low, high  # type: ignore[return-value]


SupplyKind = Literal[
    "ceiling_4way",
    "swirl",
    "slot",
    "grille",
    "nozzle",
    "displacement",
    "floor_swirl",
    "floor_tile",
]

# Effective (free) area as a share of the gross face, when the catalogue value
# isn't given. Ceiling diffusers discharge through roughly 10 to 20 % of their
# face [SrebricChen02, Zhang09]; the rest are typical values to replace with
# catalogue data (a warning says so).
EFFECTIVE_AREA_SHARE: dict[str, float] = {
    "ceiling_4way": 0.15,
    "swirl": 0.15,
    "slot": 0.5,
    "grille": 0.75,
    "nozzle": 1.0,
    "displacement": 0.3,
    "floor_swirl": 0.15,
    "floor_tile": 0.25,
}


class Supply(Placed):
    """A supply air diffuser or grille on the ceiling, a wall or the floor.

    `kind` says how it throws air (part 04): a 4-way ceiling diffuser along the
    ceiling, a swirl diffuser in a spiral, a slot, a wall grille, a long-throw
    nozzle, a displacement panel, a floor swirl or a perforated floor tile.
    Without `kind`, `throw: radial` is a 4-way ceiling diffuser and `straight` a
    grille. `effective_area_m2` is the catalogue's free area (A_k), which sets
    the jet's momentum; `discharge_angle_deg` is how far below the ceiling a
    ceiling diffuser blows, or a grille's vane deflection. A slot or nozzle is
    modelled by its throw (`throw_m` to 0.25 m/s, or `throw_constant` K).
    """

    flow_m3_h: float = Field(gt=0)
    temperature_c: float = 15.0
    throw: Literal["radial", "straight"] = "radial"
    kind: SupplyKind | None = None
    effective_area_m2: float | None = Field(default=None, gt=0)
    discharge_angle_deg: float | None = Field(default=None, ge=-90, le=90)
    throw_m: float | None = Field(default=None, gt=0)
    throw_constant: float | None = Field(default=None, gt=0)

    def resolved_kind(self, room_height_m: float) -> str:
        """Return the kind, from `throw` when not given."""
        if self.kind:
            return self.kind
        on_ceiling = self.centre[2] >= room_height_m - 1e-6
        return "ceiling_4way" if self.throw == "radial" and on_ceiling else "grille"

    def gross_area_m2(self) -> float:
        """Return the face area: the two largest sides."""
        a, b = sorted(self.size, reverse=True)[:2]
        return max(a * b, 1e-6)

    def effective_area(self, room_height_m: float) -> tuple[float, bool]:
        """Return A_k and whether it is a typical value rather than the catalogue's."""
        if self.effective_area_m2:
            return self.effective_area_m2, False
        share = EFFECTIVE_AREA_SHARE[self.resolved_kind(room_height_m)]
        return share * self.gross_area_m2(), True


class Return(Placed):
    """A return or exhaust grille; air leaves the room here.

    With several grilles, each takes a design share of the supply (its
    `flow_m3_h`, or its face area when that's not given), except the one with
    the largest share, which is left free as the pressure reference.
    """

    flow_m3_h: float | None = Field(
        default=None, gt=0, description="Design flow; shares the supply with the others"
    )


class FanSpeed(BaseModel):
    """One speed setting of a fan: its calibrated thrust and swirl.

    Thrust comes from a measured centreline speed (part 04): for a round jet,
    T = rho (pi / 4) (u_c x / B)^2 with B about 5.8. A ceiling fan needs one
    value per speed step [Babich22].
    """

    name: str
    thrust_n: float = Field(gt=0, description="Axial thrust, N")
    swirl_n: float = Field(default=0.0, ge=0, description="Tangential force, N")
    flow_m3_h: float | None = Field(default=None, gt=0)
    power_w: float | None = Field(default=None, ge=0)
    reverse: bool = Field(
        default=False,
        description="Runs against `direction`: an HVLS fan's upward setting [Yang23]",
    )


class Fan(Placed):
    """A fan that moves room air without adding any: a ceiling, bladeless or HVLS fan.

    `kind`: `disc` (a generic fan), `ceiling`, `hvls` (3 to 7 m) or `bladeless`.
    The CFD gives it a fixed thrust (`speeds`), on a disc of `diameter_m` facing
    `direction`, with swirl and a blocked hub for ceiling and HVLS fans. A
    bladeless fan is a solid body (`size`, or about its loop's size) with an
    intake and a jet carrying its primary flow, plus the thrust. Without
    `speeds`, thrust is the momentum of `flow_m3_h` through the disc
    (rho Q^2 / A), uncalibrated.
    """

    size: Vec3 = (0.0, 0.0, 0.0)
    diameter_m: float = Field(gt=0)
    flow_m3_h: float = Field(gt=0)
    direction: Vec3 = (0.0, 0.0, -1.0)
    power_w: float = Field(default=40.0, ge=0)
    kind: Literal["disc", "ceiling", "hvls", "bladeless"] = "disc"
    speeds: list[FanSpeed] = []
    hub_fraction: float = Field(
        default=0.2, ge=0, lt=1, description="Hub diameter over fan diameter"
    )
    primary_flow_m3_h: float = Field(
        default=137.0,
        gt=0,
        description="Bladeless: air through the body (about 38 L/s), not entrained air",
    )

    def speed(self, name: str | None) -> FanSpeed | None:
        """Return the named speed, or the one with the most thrust."""
        if not self.speeds:
            return None
        if name:
            for speed in self.speeds:
                if speed.name == name:
                    return speed
        return max(self.speeds, key=lambda s: s.thrust_n)


class Obstacle(Placed):
    """A solid block air can't pass through: a table, cabinet, column or counter."""


# Radiant share of each source's sensible heat [ASHRAE-RTS] (part 03). The
# radiant part lands on the room's surfaces and reaches the air from there; only
# the convective part heats the air around the source.
PEOPLE_RADIANT_FRACTION = 0.70
LIGHTS_RADIANT_FRACTION = {
    "fluorescent": 0.67,
    "recessed": 0.59,
    "led": 0.50,
    None: 0.50,
}
EQUIPMENT_RADIANT_FRACTION = {"with_fan": 0.20, "no_fan": 0.50, None: 0.20}


class PeopleGroup(Placed):
    """People spread evenly over a box: a seating area, desks or a queue.

    About 70 % of a seated person's sensible heat is radiant [ASHRAE-RTS];
    `radiant_fraction` overrides it (a 50 % sensitivity case is reasonable).
    """

    count: float = Field(ge=0)
    radiant_fraction: float | None = Field(default=None, ge=0, le=1)

    def radiant_share(self) -> float:
        """Return the radiant share of the group's heat."""
        if self.radiant_fraction is not None:
            return self.radiant_fraction
        return PEOPLE_RADIANT_FRACTION


class HeatSource(Placed):
    """Lights or equipment that give off heat.

    `subtype` picks the radiant share [ASHRAE-RTS]: lights `fluorescent` (67 %),
    `recessed` (59 %) or `led` (50 %, the default: no standard value); equipment
    `with_fan` (20 %, the default) or `no_fan` (50 %). `radiant_fraction`
    overrides both.
    """

    kind: Literal["lights", "equipment"]
    watts: float = Field(ge=0)
    subtype: Literal["led", "fluorescent", "recessed", "with_fan", "no_fan"] | None = (
        None
    )
    radiant_fraction: float | None = Field(default=None, ge=0, le=1)

    def radiant_share(self) -> float:
        """Return the radiant share of the source's heat."""
        if self.radiant_fraction is not None:
            return self.radiant_fraction
        table = (
            LIGHTS_RADIANT_FRACTION
            if self.kind == "lights"
            else EQUIPMENT_RADIANT_FRACTION
        )
        return table.get(self.subtype, table[None])


class ExternalWall(BaseModel):
    """A footprint edge that faces outdoors; heat comes in through it."""

    edge: int = Field(ge=0, description="Edge from footprint point `edge` to the next")
    u_value: float = Field(default=0.5, gt=0, description="Opaque wall, W/m²K")
    window_fraction: float = Field(default=0.0, ge=0, le=1)
    window_u_value: float = Field(default=2.8, gt=0, description="Glazing, W/m²K")
    solar_w: float = Field(default=0.0, ge=0, description="Solar gain through glass")
    sill_m: float = Field(
        default=0.9, ge=0, description="Glazing runs the wall's length from this height"
    )
    sun_altitude_deg: float = Field(
        default=30.0,
        gt=0,
        lt=90,
        description="Design sun altitude; the sun faces the wall square on",
    )


class Scenario(BaseModel):
    """The what-if knobs applied on top of a room's devices.

    Totals are spread over the room's objects in proportion to their own values.
    """

    supply_flow_m3_h: float = Field(ge=0)
    supply_c: float = Field(ge=5, le=30)
    fans_on: int = Field(ge=0)
    fan_flow_m3_h: float = Field(ge=0, description="Per fan")
    people: float = Field(ge=0)
    watts_per_person: float = Field(default=75.0, ge=0, description="Sensible heat")
    lights_w: float = Field(ge=0)
    equipment_w: float = Field(ge=0)
    outdoor_c: float = Field(default=33.0, ge=-10, le=50)
    rh_pct: float = Field(default=60.0, ge=0, le=100)
    met: float = Field(default=1.1, ge=0.8, le=4)
    clo: float = Field(default=0.5, ge=0, le=2)
    fan_speed: str | None = Field(
        default=None, description="A fan speed name; the fastest when not given"
    )
    fans_controlled: bool = Field(
        default=True,
        description="Occupants can adjust the fans: ASHRAE 55 then allows up to 2 m/s, "
        "otherwise 0.8 m/s",
    )


class Room(BaseModel):
    """A room with its cooling devices, heat sources and default scenario."""

    id: str
    name: str
    description: str = ""
    footprint: list[Point] = Field(min_length=3)
    height_m: float = Field(gt=1.5, le=20)
    supplies: list[Supply] = Field(min_length=1)
    returns: list[Return] = Field(min_length=1)
    fans: list[Fan] = []
    obstacles: list[Obstacle] = []
    people: list[PeopleGroup] = []
    heat_sources: list[HeatSource] = []
    external_walls: list[ExternalWall] = []
    fan_model: Literal["thrust", "fixed_velocity"] = Field(
        default="thrust",
        description="Fans as a fixed thrust, or (the first plan's) a fixed velocity",
    )
    outdoor_c: float = 33.0
    rh_pct: float = 60.0
    met: float = 1.1
    clo: float = 0.5

    @model_validator(mode="after")
    def _check_geometry(self) -> Self:
        if _crosses_itself(self.footprint):
            raise ValueError("footprint crosses itself")
        for item in self.placed_objects():
            low, high = item.bounds()
            if low[2] < -1e-6 or high[2] > self.height_m + 1e-6:
                raise ValueError(f"{item.name} is outside the room's height")
            if not on_or_inside(item.centre[0], item.centre[1], self.footprint):
                raise ValueError(f"{item.name} is outside the footprint")
        for wall in self.external_walls:
            if wall.edge >= len(self.footprint):
                raise ValueError(f"external wall edge {wall.edge} doesn't exist")
        return self

    def placed_objects(self) -> list[Placed]:
        """Return every placed object in the room."""
        return [
            *self.supplies,
            *self.returns,
            *self.fans,
            *self.obstacles,
            *self.people,
            *self.heat_sources,
        ]

    def default_scenario(self) -> Scenario:
        """Return the scenario that leaves every device as the room defines it."""
        return Scenario(
            supply_flow_m3_h=sum(s.flow_m3_h for s in self.supplies),
            supply_c=self.supplies[0].temperature_c,
            fans_on=len(self.fans),
            fan_flow_m3_h=self.fans[0].flow_m3_h if self.fans else 0.0,
            people=sum(p.count for p in self.people),
            lights_w=sum(h.watts for h in self.heat_sources if h.kind == "lights"),
            equipment_w=sum(
                h.watts for h in self.heat_sources if h.kind == "equipment"
            ),
            outdoor_c=self.outdoor_c,
            rh_pct=self.rh_pct,
            met=self.met,
            clo=self.clo,
        )

    def floor_area_m2(self) -> float:
        """Return the footprint's area by the shoelace formula."""
        points = self.footprint
        twice = sum(
            x1 * y2 - x2 * y1
            for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1], strict=True)
        )
        return abs(twice) / 2

    def edge_length_m(self, edge: int) -> float:
        """Return the length of footprint edge `edge`."""
        (x1, y1) = self.footprint[edge]
        (x2, y2) = self.footprint[(edge + 1) % len(self.footprint)]
        return ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5

    def perimeter_m(self) -> float:
        """Return the footprint's perimeter."""
        return sum(self.edge_length_m(i) for i in range(len(self.footprint)))


def point_in_polygon(x: float, y: float, polygon: list[Point]) -> bool:
    """Return whether a point is inside a polygon, by ray casting."""
    inside = False
    count = len(polygon)
    for i in range(count):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % count]
        if (y1 > y) != (y2 > y):
            crossing = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < crossing:
                inside = not inside
    return inside


def on_or_inside(
    x: float, y: float, polygon: list[Point], tolerance: float = 0.01
) -> bool:
    """Return whether a point is inside a polygon or on its outline."""
    if point_in_polygon(x, y, polygon):
        return True
    count = len(polygon)
    return any(
        _distance_to_segment((x, y), polygon[i], polygon[(i + 1) % count]) <= tolerance
        for i in range(count)
    )


def _distance_to_segment(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    share = 0.0 if length == 0 else ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length
    share = min(1.0, max(0.0, share))
    nearest = (a[0] + share * dx, a[1] + share * dy)
    return ((p[0] - nearest[0]) ** 2 + (p[1] - nearest[1]) ** 2) ** 0.5


def _crosses_itself(polygon: list[Point]) -> bool:
    count = len(polygon)
    edges = [(polygon[i], polygon[(i + 1) % count]) for i in range(count)]
    for i in range(count):
        for j in range(i + 1, count):
            if j == i + 1 or (i == 0 and j == count - 1):
                continue
            if _segments_cross(*edges[i], *edges[j]):
                return True
    return False


def _segments_cross(a: Point, b: Point, c: Point, d: Point) -> bool:
    def side(p: Point, q: Point, r: Point) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    return (side(a, b, c) * side(a, b, d) < 0) and (side(c, d, a) * side(c, d, b) < 0)
