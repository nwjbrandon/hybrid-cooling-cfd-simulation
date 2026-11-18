"""Define a room, its cooling devices and heat sources, and the what-if scenario.

Coordinates are metres with the origin at a footprint corner, x and y on the floor
and z up. Every object is a box given by its centre and size.
"""

import math
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from simulation.duct_models import DuctNetwork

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

    model: str | None = Field(
        default=None, description="A diffuser in library/diffusers; values here win"
    )
    flow_m3_h: float = Field(gt=0)
    temperature_c: float = 15.0
    throw: Literal["radial", "straight"] = "radial"
    kind: SupplyKind | None = None
    effective_area_m2: float | None = Field(default=None, gt=0)
    discharge_angle_deg: float | None = Field(default=None, ge=-90, le=90)
    throw_m: float | None = Field(default=None, gt=0)
    throw_constant: float | None = Field(default=None, gt=0)
    system: str | None = Field(
        default=None, description="The air-handling unit (systems) it belongs to"
    )
    gasper: bool = Field(
        default=False,
        description="A personal air outlet over a seat: on only when the scenario "
        "says `gaspers_on`",
    )

    @model_validator(mode="before")
    @classmethod
    def _library(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("model"):
            from simulation.library import apply_model

            return apply_model("diffusers", data)
        return data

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
    model: str | None = Field(
        default=None, description="A fan in library/fans; values here win"
    )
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

    @model_validator(mode="before")
    @classmethod
    def _library(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("model"):
            from simulation.library import apply_model

            return apply_model("fans", data)
        return data

    def speed(self, name: str | None) -> FanSpeed | None:
        """Return the named speed, or the one with the most thrust."""
        if not self.speeds:
            return None
        if name:
            for speed in self.speeds:
                if speed.name == name:
                    return speed
        return max(self.speeds, key=lambda s: s.thrust_n)


def _no_required_centre(schema: dict) -> None:
    schema["required"] = ["name"]


class Obstacle(Placed):
    """A solid block air can't pass through: a table, cabinet, column or counter.

    A box by `centre` and `size`, or (part 07) a `polygon` in plan extruded over
    `z_m` (bottom, top), with optional `holes`: a round column, an L-shaped
    island, a raked tier. `walkable` makes its top a floor: the occupied zone is
    measured from it (raked seating, a mezzanine).
    """

    polygon: list[Point] | None = Field(
        default=None, min_length=3, description="Plan outline, extruded over z_m"
    )
    holes: list[list[Point]] = Field(default=[], description="Holes in the polygon")
    z_m: tuple[float, float] | None = Field(
        default=None, description="Bottom and top of a polygon obstacle"
    )
    walkable: bool = Field(
        default=False,
        description="People stand on its top: the occupied zone is above it",
    )

    model_config = {"json_schema_extra": _no_required_centre}

    @model_validator(mode="before")
    @classmethod
    def _from_polygon(cls, data: Any) -> Any:
        if not isinstance(data, dict) or not data.get("polygon"):
            return data
        if not data.get("z_m"):
            raise ValueError("a polygon obstacle needs z_m: [bottom, top]")
        (z0, z1), points = data["z_m"], data["polygon"]
        xs, ys = [float(p[0]) for p in points], [float(p[1]) for p in points]
        return data | {
            "centre": ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (z0 + z1) / 2),
            "size": (max(xs) - min(xs), max(ys) - min(ys), z1 - z0),
        }

    def outline(self) -> list[Point]:
        """Return the plan outline: the polygon, or the box's rectangle."""
        if self.polygon:
            return list(self.polygon)
        (x0, y0, _), (x1, y1, _) = self.bounds()
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


class Level(BaseModel):
    """A floor above the ground: a slab whose top is at `z_m`, with voids.

    The slab covers `outline` (the room's footprint when not given) less its
    `voids` (an atrium, a stair well), so warm air rises through the voids to
    the levels above. People on a level are in its occupied zone, measured from
    its top.
    """

    name: str
    z_m: float = Field(gt=0, description="Top of the slab, where people stand")
    thickness_m: float = Field(default=0.3, gt=0)
    outline: list[Point] | None = Field(default=None, min_length=3)
    voids: list[list[Point]] = []

    def slab(self, footprint: list[Point]) -> Obstacle:
        """Return the slab as a walkable polygon obstacle with the voids as holes."""
        return Obstacle(
            name=f"{self.name} slab",
            polygon=self.outline or footprint,
            holes=self.voids,
            z_m=(self.z_m - self.thickness_m, self.z_m),
            walkable=True,
        )


class System(BaseModel):
    """An air-handling unit: its supplies' temperature and its duct network.

    Supplies name their system; one without a name belongs to the first. With
    `supply_c`, the system's supplies blow at it (a scenario's `supply_c` still
    moves every supply by the same amount).
    """

    name: str
    supply_c: float | None = Field(default=None, ge=5, le=30)
    ducts: DuctNetwork | None = None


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


# Per-person CO2 and moisture by posture (part 05): CO2 [Persily17] at 1.2 met
# seated and about 1.6 met standing; moisture from ASHRAE Fundamentals ch. 18
# latent gains (45 W seated, 60 W standing, at 2,450 J/g).
CO2_L_S = {"seated": 0.0046, "standing": 0.0062}
MOISTURE_G_H = {"seated": 66.0, "standing": 88.0}
BODY_SIZE_M = {"seated": (0.4, 0.4, 1.2), "standing": (0.4, 0.3, 1.7)}


class PeopleGroup(Placed):
    """People in a box: a seating area, desks, a queue or a crowd.

    `model` (part 05): `box` spreads them over the box (P1: convective heat in
    the air, radiant on the room's surfaces); `bodies` cuts each person out of
    the mesh as a heated block (P2, needs cells of about 10 cm); `crowd` gives
    a density per m² instead of a count, with optional drag where jets cross it.
    About 70 % of a seated person's sensible heat is radiant [ASHRAE-RTS];
    `radiant_fraction` overrides it (a 50 % sensitivity case is reasonable).
    """

    count: float = Field(ge=0)
    radiant_fraction: float | None = Field(default=None, ge=0, le=1)
    model: Literal["box", "bodies", "crowd"] = "box"
    posture: Literal["seated", "standing"] = "seated"
    density_per_m2: float | None = Field(default=None, ge=0)
    crowd_drag: bool = Field(
        default=False,
        description="Drag on air crossing a crowd (a canopy analogy, not validated)",
    )
    layout: list[Point] | None = Field(
        default=None,
        description="Where each person stands or sits, for `bodies`; a regular "
        "pattern in the box if not given",
    )
    co2_l_s: float | None = Field(default=None, ge=0, description="Per person")
    moisture_g_h: float | None = Field(default=None, ge=0, description="Per person")

    def people(self) -> float:
        """Return the people: `count`, or density times the box's floor area."""
        if self.model == "crowd" and self.density_per_m2 is not None:
            return self.density_per_m2 * self.size[0] * self.size[1]
        return self.count

    def co2_rate_l_s(self) -> float:
        """Return CO2 per person, L/s."""
        return self.co2_l_s if self.co2_l_s is not None else CO2_L_S[self.posture]

    def moisture_rate_g_h(self) -> float:
        """Return moisture per person, g/h."""
        if self.moisture_g_h is not None:
            return self.moisture_g_h
        return MOISTURE_G_H[self.posture]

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


class AirCurtain(BaseModel):
    """A downward jet across the top of a door, scored by how much exchange it stops."""

    speed_m_s: float = Field(default=6.0, gt=0, description="At the nozzle")
    angle_deg: float = Field(
        default=15.0, ge=0, le=45, description="Tilted outward from vertical"
    )
    depth_m: float = Field(default=0.1, gt=0, description="Nozzle depth")


class Opening(BaseModel):
    """A door or open side in a wall: air moves through it both ways.

    `centre`/`size` give the rectangle on the wall (size 0 across the wall).
    `model`: `O1` is a pressure boundary on the opening itself; `O2` (the
    default for doors) meshes a buffer of outdoor air beyond it, `buffer_m`
    deep, whose far sides are the pressure boundary: a door-plane boundary
    dominated the error in a door-jet validation [Singh25]. `connects_to` is
    `outdoors` or a space in a terminal file (part 08). `outside_c`,
    `outside_co2_ppm` and `outside_pressure_pa` describe the air beyond when it
    isn't still outdoor air: a neighbouring space, as written in the room file
    or set by the terminal network for a drill-down run.
    """

    name: str
    centre: Vec3
    size: Vec3
    kind: Literal["door_hinged", "door_sliding", "open_side", "transfer_grille"] = (
        "door_hinged"
    )
    state: Literal["open", "closed"] = "open"
    connects_to: str = "outdoors"
    model: Literal["auto", "O1", "O2"] = "auto"
    buffer_m: float | None = Field(default=None, gt=0)
    air_curtain: AirCurtain | None = None
    outside_c: float | None = Field(
        default=None,
        ge=-10,
        le=50,
        description="Temperature of the air beyond; the scenario's outdoor air if "
        "not given",
    )
    outside_co2_ppm: float | None = Field(
        default=None, ge=0, description="CO2 beyond, ppm above outdoor (0 outdoors)"
    )
    outside_pressure_pa: float = Field(
        default=0.0,
        ge=-200,
        le=200,
        description="Pressure beyond, above still outdoor air's, at the room's floor",
    )

    def beyond_c(self, outdoor_c: float) -> float:
        """Return the temperature of the air beyond the opening."""
        return outdoor_c if self.outside_c is None else self.outside_c

    def resolved_model(self) -> str:
        """Return O2 for doors and grilles, O1 for open sides, unless set."""
        if self.model != "auto":
            return self.model
        return "O1" if self.kind == "open_side" else "O2"

    def width_m(self) -> float:
        """Return the opening's width along the wall."""
        return max(self.size[0], self.size[1])

    def height_m(self) -> float:
        """Return the opening's height."""
        return self.size[2]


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


class Gap(BaseModel):
    """An opening in a partition: a rectangle on its plane (size 0 across it)."""

    centre: Vec3
    size: Vec3


class Partition(BaseModel):
    """A thin internal wall, meshed as a baffle, with gaps air passes through.

    It runs along x or y, from the floor to the roof unless `z_m` limits it;
    joining spaces into one case (the whole terminal, part 08) puts one on every
    shared wall, over the heights both spaces have, with a gap at each paired
    opening.
    """

    name: str
    start: Point
    end: Point
    z_m: tuple[float, float] | None = Field(
        default=None, description="Bottom and top; floor to roof if not given"
    )
    gaps: list[Gap] = []

    @model_validator(mode="after")
    def _check_axis(self) -> Self:
        if (
            abs(self.start[0] - self.end[0]) > 1e-9
            and abs(self.start[1] - self.end[1]) > 1e-9
        ):
            raise ValueError(f"partition {self.name} must run along x or y")
        return self

    def along_x(self) -> bool:
        """Return whether the partition runs along x (its plane is y = const)."""
        return abs(self.start[1] - self.end[1]) <= 1e-9


class BodyCut(BaseModel):
    """Solid drawn in a side view (x-z) or end view (y-z), across `extent`.

    A car's dashboard, the space ahead of the raked windscreen and behind the
    rear window (part 15): staircased on the grid, as a cabin's section is.
    """

    name: str
    plane: Literal["xz", "yz"] = "xz"
    polygon: list[Point] = Field(min_length=3)
    extent: tuple[float, float] | None = Field(
        default=None, description="Across the plane (y for xz, x for yz); all if empty"
    )


class GlazingPanel(BaseModel):
    """A flat window the sun shines through: four corners and how much it lets in."""

    name: str
    corners: list[Vec3] = Field(min_length=4, max_length=4)
    transmittance: float = Field(
        default=0.5, gt=0, le=1, description="Share of the sun's direct beam let in"
    )

    def normal_and_area(self) -> tuple[tuple[float, float, float], float]:
        """Return the panel's unit normal (corner order, right-handed) and area."""
        a, b, c, d = self.corners
        u = [c[i] - a[i] for i in range(3)]
        v = [d[i] - b[i] for i in range(3)]
        n = (
            u[1] * v[2] - u[2] * v[1],
            u[2] * v[0] - u[0] * v[2],
            u[0] * v[1] - u[1] * v[0],
        )
        length = math.sqrt(sum(x * x for x in n))
        return tuple(x / length for x in n), length / 2  # type: ignore[return-value]


class Region(BaseModel):
    """A named part of the room whose comfort is also reported on its own."""

    name: str
    polygon: list[Point] = Field(min_length=3)
    z_m: tuple[float, float] | None = Field(
        default=None, description="Bottom and top; the whole height if not given"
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
    outdoor_air_fraction: float = Field(
        default=1.0,
        gt=0,
        le=1,
        description="Share of the supply that is outdoor air (the rest recirculated)",
    )
    outdoor_co2_ppm: float = Field(default=420.0, ge=0)
    outdoor_rh_pct: float = Field(
        default=60.0,
        ge=0,
        le=100,
        description="Outdoor air coming in through openings; set it for the site",
    )
    met: float = Field(default=1.1, ge=0.8, le=4)
    clo: float = Field(default=0.5, ge=0, le=2)
    fan_speed: str | None = Field(
        default=None, description="A fan speed name; the fastest when not given"
    )
    target_room_c: float | None = Field(
        default=None,
        ge=18,
        le=30,
        description="Solve the supply temperature for this occupied mean (holding "
        "the flow); the CFD reports what it actually got",
    )
    sun_azimuth_deg: float = Field(
        default=180.0,
        ge=0,
        lt=360,
        description="Where the sun is: 0 toward +y, 90 toward +x (glazing panels)",
    )
    sun_altitude_deg: float = Field(default=60.0, ge=0, le=90)
    sun_w_m2: float = Field(
        default=0.0, ge=0, le=1400, description="Direct beam on the glazing panels"
    )
    speed_kmh: float | None = Field(
        default=None,
        ge=0,
        le=350,
        description="A vehicle's speed: the outside surface coefficient rises with it",
    )
    gaspers_on: bool = Field(
        default=False, description="Cabins: the personal air outlets are open"
    )
    cabin_pressure_kpa: float | None = Field(
        default=None,
        ge=50,
        le=110,
        description="Aircraft cabin pressure: air density, viscosity and expansion "
        "follow it (75 kPa at 2,440 m); empty for a building at sea level",
    )
    door_states: dict[str, Literal["open", "closed"]] = Field(
        default_factory=dict,
        description="Open or close the room's doors and openings by name",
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
    height_m: float = Field(
        gt=1.0,
        le=40,
        description="Floor to roof: a car from 1 m, halls and atria up to 40 m",
    )
    supplies: list[Supply] = Field(min_length=1)
    returns: list[Return] = Field(min_length=1)
    fans: list[Fan] = []
    obstacles: list[Obstacle] = []
    people: list[PeopleGroup] = []
    heat_sources: list[HeatSource] = []
    external_walls: list[ExternalWall] = []
    openings: list[Opening] = []
    levels: list[Level] = Field(
        default=[], description="Floors above the ground: slabs with voids"
    )
    systems: list[System] = Field(
        default=[],
        description="Air-handling units, each with its supply temperature and ducts",
    )
    kind: Literal["room", "cabin", "bus", "train_car", "car"] = Field(
        default="room",
        description="An aircraft cabin, bus or train car is a cross-section "
        "(`section`, in y-z) along x",
    )
    section: list[Point] | None = Field(
        default=None,
        min_length=3,
        description="Cabin cross-section, (y, z) points: the lining, crown and "
        "floor; cells outside it are solid",
    )
    periodic: bool = Field(
        default=False,
        description="The ends along x repeat (cyclic): a section of identical seat "
        "rows from a longer cabin",
    )
    body: list[BodyCut] = Field(
        default=[], description="Solid cut from the box in a side or end view (cars)"
    )
    glazing: list[GlazingPanel] = Field(
        default=[], description="Windows the sun's beam is traced through (vehicles)"
    )
    partitions: list[Partition] = Field(
        default=[], description="Thin internal walls with gaps (baffles)"
    )
    regions: list[Region] = Field(
        default=[], description="Named parts reported on their own"
    )
    semi_outdoor: bool = Field(
        default=False,
        description="A concourse or hall open to outdoors: also report UTCI and WBGT",
    )
    ducts: DuctNetwork | None = Field(
        default=None,
        description="Supply ducts from the fan to the diffusers: the network, not "
        "design shares, then sets each diffuser's flow",
    )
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
        for opening in self.openings:
            if self.opening_edge(opening) is None:
                raise ValueError(f"{opening.name} isn't on a wall of the footprint")
        for level in self.levels:
            if level.z_m - level.thickness_m <= 0 or level.z_m + 2.0 > self.height_m:
                raise ValueError(
                    f"{level.name} must sit above the floor with 2 m of air above it"
                )
        self._check_systems()
        self._check_cabin()
        return self

    def _check_cabin(self) -> None:
        if self.kind not in ("room", "car") and self.section is None:
            raise ValueError(f"a {self.kind} needs its cross-section (`section`)")
        if self.section is not None:
            ys = [p[0] for p in self.section]
            zs = [p[1] for p in self.section]
            if min(zs) < -1e-6 or max(zs) > self.height_m + 1e-6:
                raise ValueError("the section must lie within the room's height")
            fy = [p[1] for p in self.footprint]
            if min(ys) < min(fy) - 1e-6 or max(ys) > max(fy) + 1e-6:
                raise ValueError("the section must lie within the footprint's width")
        if self.periodic:
            xs = sorted({round(p[0], 6) for p in self.footprint})
            if len(self.footprint) != 4 or len(xs) != 2:
                raise ValueError(
                    "a periodic room's footprint must be a rectangle along x"
                )
            for opening in self.openings:
                if min(abs(opening.centre[0] - x) for x in xs) < 1e-6:
                    raise ValueError(
                        f"{opening.name} is on a periodic end: the ends repeat"
                    )

    def section_contains(self, y: float, z: float) -> bool:
        """Return whether a point of the cross-section is in the cabin's air."""
        return self.section is None or on_or_inside(y, z, self.section)

    def _check_systems(self) -> None:
        names = [s.name for s in self.systems]
        if len(set(names)) != len(names):
            raise ValueError("system names must be unique")
        if self.systems and self.ducts:
            raise ValueError("with systems, give each system its own ducts")
        for supply in self.supplies:
            if supply.system and supply.system not in names:
                raise ValueError(f"{supply.name}: no system named {supply.system}")
        for name, network, supplies in self.duct_networks():
            wanted = {s.name for s in supplies}
            terminals = {s.to for s in network.segments if s.terminal}
            if terminals != wanted:
                missing = ", ".join(sorted(wanted - terminals)) or "none"
                unknown = ", ".join(sorted(terminals - wanted)) or "none"
                where = f"{name}'s ducts" if name else "ducts"
                raise ValueError(
                    f"{where} must end at every supply by name "
                    f"(not reached: {missing}; no such supply: {unknown})"
                )

    def system_of(self, supply: Supply) -> System | None:
        """Return the system a supply belongs to (the first when it names none)."""
        if not self.systems:
            return None
        name = supply.system or self.systems[0].name
        return next(s for s in self.systems if s.name == name)

    def supply_temperature_c(self, supply: Supply) -> float:
        """Return a supply's design temperature: its system's, else its own."""
        system = self.system_of(supply)
        if system and system.supply_c is not None:
            return system.supply_c
        return supply.temperature_c

    def duct_networks(self) -> list[tuple[str | None, DuctNetwork, list[Supply]]]:
        """Return each duct network with the supplies it feeds."""
        if self.ducts:
            return [(None, self.ducts, list(self.supplies))]
        return [
            (
                system.name,
                system.ducts,
                [s for s in self.supplies if self.system_of(s) is system],
            )
            for system in self.systems
            if system.ducts
        ]

    def solids(self) -> list[Obstacle]:
        """Return every solid: the obstacles and the levels' slabs."""
        return [*self.obstacles, *(level.slab(self.footprint) for level in self.levels)]

    def floors(self) -> list[tuple[float, list[Point], list[list[Point]]]]:
        """Return each floor people stand on: height, outline and holes.

        The ground, each level's slab top and each walkable obstacle's top.
        """
        floors: list[tuple[float, list[Point], list[list[Point]]]] = [
            (0.0, list(self.footprint), [])
        ]
        for solid in self.solids():
            if solid.walkable:
                floors.append((solid.bounds()[1][2], solid.outline(), solid.holes))
        return floors

    def opening_edge(self, opening: Opening) -> int | None:
        """Return the footprint edge an opening lies on, or None."""
        x, y, _ = opening.centre
        count = len(self.footprint)
        for edge in range(count):
            a, b = self.footprint[edge], self.footprint[(edge + 1) % count]
            if _distance_to_segment((x, y), a, b) <= 0.05:
                return edge
        return None

    def for_scenario(self, scenario: Scenario) -> Self:
        """Return the room as a scenario runs it: doors set, gaspers on or off."""
        room = self.with_door_states(scenario.door_states)
        if scenario.gaspers_on or not any(s.gasper for s in room.supplies):
            return room
        return room.model_copy(
            update={"supplies": [s for s in room.supplies if not s.gasper]}
        )

    def with_door_states(self, states: dict[str, str]) -> Self:
        """Return the room with its openings set open or closed by a scenario."""
        if not states:
            return self
        names = {o.name for o in self.openings}
        unknown = sorted(set(states) - names)
        if unknown:
            raise ValueError(f"No opening named {', '.join(unknown)} in {self.name}")
        openings = [
            o.model_copy(update={"state": states.get(o.name, o.state)})
            for o in self.openings
        ]
        return self.model_copy(update={"openings": openings})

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
            supply_flow_m3_h=sum(s.flow_m3_h for s in self.supplies if not s.gasper),
            supply_c=self.supply_temperature_c(self.supplies[0]),
            fans_on=len(self.fans),
            fan_flow_m3_h=self.fans[0].flow_m3_h if self.fans else 0.0,
            people=sum(p.people() for p in self.people),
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


def polygon_area(points: list[Point]) -> float:
    """Return a polygon's area by the shoelace formula."""
    twice = sum(
        x1 * y2 - x2 * y1
        for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1], strict=True)
    )
    return abs(twice) / 2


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
