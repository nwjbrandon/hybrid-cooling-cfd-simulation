"""Write the bus and train-car templates (part 15).

    uv run python scripts/vehicle_templates.py

Both are cross-sections along x with near-vertical sides, so their doors sit on
the footprint's long edges. The city bus follows the Michigan bus [ZhangZ20bus]
(size, doors, supply, return, fresh-air share); standing passengers are at 4 a
square metre [EN15663]; the metro car's supply is at the 14-16 °C of
[Mommert26]. Everything else is typical, invented: confirm against the
operator's vehicle data.
"""

from pathlib import Path

from cabin_templates import _value, inline

HEIGHT_M = 2.2


def _section(width: float, wall: float) -> list[list[float]]:
    """Return a vehicle's cross-section: vertical sides, a rounded roof."""
    return [
        [0, 0],
        [width, 0],
        [width, wall],
        [round(width - 0.2, 3), 2.2],
        [0.2, 2.2],
        [0, wall],
    ]


def bus() -> str:
    """Return the city bus: the Michigan bus's size, doors and air [ZhangZ20bus]."""
    length, width, wall = 12.1, 2.58, 1.9
    lines = [
        "# yaml-language-server: $schema=../room.schema.json",
        "# Written by scripts/vehicle_templates.py: a 12 m city bus (part 15).",
        "# From the Michigan bus [ZhangZ20bus]: 12.1 x 2.58 m, front and rear doors on",
        "# the kerb side, 70.8 m³/min through ceiling vents on both sides blowing",
        "# down, a 1.22 x 0.46 m front return, 20 % fresh air. Interior height, seats,",
        "# glazing and sun are typical, invented.",
        "id: template-city-bus",
        "name: City bus",
        "description: >-",
        "  A 12 m city bus with front and rear doors on the kerb side, 40 seats and",
        "  standing room in the aisle, ceiling vent rows and a front return. After the",
        "  Michigan bus; invented where that paper gives nothing.",
        "kind: bus",
        f"footprint: {_value([[0, 0], [length, 0], [length, width], [0, width]])}",
        f"height_m: {HEIGHT_M}",
        f"section: {_value(_section(width, wall))}",
        "scenario: {outdoor_air_fraction: 0.2}  # 20 % fresh air [ZhangZ20bus]",
        "supplies:  # 70.8 m³/min through vent rows along both sides of the ceiling",
    ]
    for side, y in (("left", 0.5), ("right", round(width - 0.5, 3))):
        slot = inline(
            name=f"Vent row {side}",
            kind="slot",
            centre=[length / 2, y, 2.2],
            size=[length - 1.0, 0.05, 0],
            flow_m3_h=2124,
            temperature_c=15,
            throw_m=1.2,
        )
        lines.append(f"  - {slot}")
    return_grille = inline(
        name="Front return", centre=[0, 1.29, 1.6], size=[0, 1.22, 0.46]
    )
    lines += [
        "returns:  # one front return, 1.22 x 0.46 m",
        f"  - {return_grille}",
        "obstacles:  # double seats either side of the aisle, clear of the doors",
    ]
    people = []
    rows = [round(2.4 + k * 0.75, 3) for k in range(7)]
    rows += [round(9.4 + k * 0.75, 3) for k in range(3)]
    for row, x in enumerate(rows, 1):
        for side, y in (("L", 0.55), ("R", round(width - 0.55, 3))):
            seat = inline(
                name=f"Seat {row}{side}", centre=[x, y, 0.35], size=[0.45, 0.9, 0.2]
            )
            lines.append(f"  - {seat}")
            people.append(
                "  - "
                + inline(
                    name=f"Seated {row}{side}",
                    centre=[x, y, 0.65],
                    size=[0.4, 0.85, 1.3],
                    count=2,
                    posture="seated",
                )
            )
    standing = inline(
        name="Standing",
        centre=[6.75, 1.29, 0.85],
        size=[9.5, 0.6, 1.7],
        count=0,
        model="crowd",
        posture="standing",
        density_per_m2=4,
    )
    lines += [
        "people:  # 40 seated and about 23 standing in the aisle at 4 a square metre",
        *people,
        f"  - {standing}",
        "heat_sources:",
        "  - "
        + inline(
            name="Lights",
            kind="lights",
            subtype="led",
            centre=[6, 1.29, 2.15],
            size=[11, 1.5, 0.1],
            watts=300,
        ),
        "external_walls:  # glazed sides; sun on the kerb side",
        "  - " + inline(edge=0, window_fraction=0.5, window_u_value=5.0, solar_w=2000),
        "  - " + inline(edge=2, window_fraction=0.5, window_u_value=5.0, solar_w=500),
        "openings:  # front and rear doors on the kerb side (y = 0), shut while moving",
        "  - "
        + inline(
            name="Front door",
            kind="door_sliding",
            centre=[1.1, 0, 0.95],
            size=[1.2, 0, 1.9],
            state="closed",
        ),
        "  - "
        + inline(
            name="Rear door",
            kind="door_sliding",
            centre=[8.55, 0, 0.95],
            size=[1.2, 0, 1.9],
            state="closed",
        ),
        "outdoor_c: 32",
        "rh_pct: 60",
        "met: 1.2",
        "clo: 0.5",
        "scenarios:",
        "  at-stop: {door_states: {Front door: open, Rear door: open}}",
        "",
    ]
    return "\n".join(lines)


def mrt_car() -> str:
    """Return an MRT car: 23 m, four doors a side, benches, open gangways."""
    length, width, wall = 22.8, 3.2, 1.9
    doors = [2.85, 8.55, 14.25, 19.95]
    lines = [
        "# yaml-language-server: $schema=../room.schema.json",
        "# Written by scripts/vehicle_templates.py: a metro car (part 15). Typical,",
        "# invented values: confirm against the operator's vehicle data.",
        "id: template-mrt-car",
        "name: MRT car",
        "description: >-",
        "  A 22.8 m metro car with four doors a side, longitudinal benches between",
        "  them and a standing crowd in the middle; open gangways to the next cars",
        "  (periodic ends). Ceiling slot supply. Invented for the demo.",
        "kind: train_car",
        "periodic: true",
        f"footprint: {_value([[0, 0], [length, 0], [length, width], [0, width]])}",
        f"height_m: {HEIGHT_M}",
        f"section: {_value(_section(width, wall))}",
        "supplies:  # two ceiling slots along the car, 15 °C",
    ]
    for side, y in (("left", 1.2), ("right", 2.0)):
        slot = inline(
            name=f"Ceiling slot {side}",
            kind="slot",
            centre=[length / 2, y, 2.2],
            size=[length - 1.0, 0.05, 0],
            flow_m3_h=3600,
            temperature_c=15,
            throw_m=1.2,
        )
        lines.append(f"  - {slot}")
    lines += ["returns:  # ceiling returns between the slots"]
    for k, x in enumerate((5.7, 11.4, 17.1)):
        grille = inline(
            name=f"Return {k + 1}", centre=[x, 1.6, 2.2], size=[0.6, 0.3, 0]
        )
        lines.append(f"  - {grille}")
    lines.append("obstacles:  # longitudinal benches between the doors, both sides")
    people = []
    edges = [0.0, *[d for x in doors for d in (x - 0.85, x + 0.85)], length]
    for k in range(0, len(edges), 2):
        x0, x1 = edges[k], edges[k + 1]
        if x1 - x0 < 1.0:
            continue
        for side, y in (("L", 0.25), ("R", round(width - 0.25, 3))):
            name = f"Bench {k // 2 + 1}{side}"
            centre = [round((x0 + x1) / 2, 3), y, 0.35]
            lines.append(
                "  - "
                + inline(name=name, centre=centre, size=[round(x1 - x0, 3), 0.45, 0.2])
            )
            seats = int((x1 - x0) // 0.45)
            people.append(
                "  - "
                + inline(
                    name=f"Seated {name[6:]}",
                    centre=[centre[0], y, 0.65],
                    size=[round(x1 - x0, 3), 0.45, 1.3],
                    count=seats,
                    posture="seated",
                )
            )
    standing = inline(
        name="Standing",
        centre=[length / 2, width / 2, 0.85],
        size=[length - 0.4, 1.4, 1.7],
        count=0,
        model="crowd",
        posture="standing",
        density_per_m2=4,
    )
    lines += [
        "people:  # seated on the benches; standing at 4 a square metre",
        *people,
        f"  - {standing}",
        "heat_sources:",
        "  - "
        + inline(
            name="Lights",
            kind="lights",
            subtype="led",
            centre=[length / 2, width / 2, 2.15],
            size=[length - 1, 2, 0.1],
            watts=1200,
        ),
        "external_walls:  # glazed sides, sun on one",
        "  - " + inline(edge=0, window_fraction=0.4, window_u_value=5.0, solar_w=2500),
        "  - " + inline(edge=2, window_fraction=0.4, window_u_value=5.0, solar_w=600),
        "openings:  # four doors a side, shut while moving",
    ]
    for side, y in (("left", 0), ("right", width)):
        for k, x in enumerate(doors):
            door = inline(
                name=f"Door {side} {k + 1}",
                kind="door_sliding",
                centre=[x, y, 0.95],
                size=[1.45, 0, 1.9],
                state="closed",
            )
            lines.append(f"  - {door}")
    left = ", ".join(f"Door left {k + 1}: open" for k in range(len(doors)))
    lines += [
        "outdoor_c: 33",
        "rh_pct: 65",
        "met: 1.3",
        "clo: 0.5",
        "scenarios:",
        f"  at-platform: {{door_states: {{{left}}}}}",
        "  underground: {outdoor_c: 25}  # screen doors, platform ~25 °C [MOT24]",
        "",
    ]
    return "\n".join(lines)


def small_car() -> str:
    """Return a small car: a box with the dashboard and window rakes cut away."""
    length, width, height = 2.0, 1.4, 1.2
    lines = [
        "# yaml-language-server: $schema=../room.schema.json",
        "# Written by scripts/vehicle_templates.py: a small car's cabin (part 15).",
        "# Blower 0.12 m³/s at medium, recirculating, supply near 10 °C once settled",
        "# [Zhou19] (the same authors give 0.072 m³/s in 2020). Dimensions, glazing,",
        "# its transmittance are typical, invented: none of the papers gives them.",
        "id: template-small-car",
        "name: Small car",
        "description: >-",
        "  A small car's cabin, 2 x 1.4 x 1.2 m: dashboard, raked windscreen and rear",
        "  window cut from a box, four face vents, four occupants (driver on the",
        "  right). Invented for the demo.",
        "kind: car",
        f"footprint: {_value([[0, 0], [length, 0], [length, width], [0, width]])}",
        f"height_m: {height}",
        "body:  # side view (x forward from the windscreen base to the back, z up)",
        "  - "
        + inline(
            name="Dashboard and windscreen",
            plane="xz",
            polygon=[[0, 0.5], [0.55, 0.5], [0.55, 0.85], [1.0, 1.2], [0, 1.2]],
        ),
        "  - "
        + inline(
            name="Firewall",
            plane="xz",
            polygon=[[0, 0], [0.15, 0], [0.15, 0.5], [0, 0.5]],
        ),
        "  - "
        + inline(
            name="Rear window",
            plane="xz",
            polygon=[[2.0, 0.75], [2.0, 1.2], [1.65, 1.2]],
        ),
        "glazing:  # the sun's beam through the windows (transmittance typical)",
        "  - "
        + inline(
            name="Windscreen",
            corners=[
                [0.55, 0.05, 0.85],
                [0.55, 1.35, 0.85],
                [1.0, 1.35, 1.2],
                [1.0, 0.05, 1.2],
            ],
            transmittance=0.5,
        ),
        "  - "
        + inline(
            name="Left windows",
            corners=[[0.6, 0, 0.8], [1.7, 0, 0.8], [1.7, 0, 1.1], [0.6, 0, 1.1]],
            transmittance=0.6,
        ),
        "  - "
        + inline(
            name="Right windows",
            corners=[
                [0.6, 1.4, 0.8],
                [1.7, 1.4, 0.8],
                [1.7, 1.4, 1.1],
                [0.6, 1.4, 1.1],
            ],
            transmittance=0.6,
        ),
        "  - "
        + inline(
            name="Rear window",
            corners=[
                [2.0, 0.1, 0.75],
                [2.0, 1.3, 0.75],
                [1.65, 1.3, 1.2],
                [1.65, 0.1, 1.2],
            ],
            transmittance=0.6,
        ),
        "supplies:  # four face vents on the dashboard, 0.12 m³/s together [Zhou19]",
    ]
    for k, y in enumerate((0.2, 0.55, 0.85, 1.2), 1):
        vent = inline(
            name=f"Face vent {k}",
            centre=[0.55, y, 0.72],
            size=[0, 0.12, 0.06],
            flow_m3_h=108,
            temperature_c=10,
        )
        lines.append(f"  - {vent}")
    lines += [
        "returns:  # the recirculation intake low in the passenger footwell",
        "  - "
        + inline(
            name="Recirculation intake", centre=[0.15, 0.4, 0.25], size=[0, 0.25, 0.12]
        ),
        "obstacles:  # seat pans and backs",
    ]
    people = []
    seats = [("Driver", 0.95, 1.0), ("Front passenger", 0.95, 0.4)]
    seats += [("Rear left", 1.6, 0.35), ("Rear right", 1.6, 1.05)]
    for name, x, y in seats:
        lines.append(
            "  - "
            + inline(name=f"{name} seat", centre=[x, y, 0.3], size=[0.45, 0.45, 0.1])
        )
        lines.append(
            "  - "
            + inline(
                name=f"{name} back",
                centre=[round(x + 0.25, 3), y, 0.65],
                size=[0.06, 0.45, 0.6],
            )
        )
        people.append(
            "  - "
            + inline(
                name=name,
                centre=[x, y, 0.6],
                size=[0.4, 0.4, 1.0],
                count=1,
                posture="seated",
            )
        )
    lines += [
        "people:",
        *people,
        "external_walls:  # the doors and roof, conduction only (the sun is traced)",
        "  - " + inline(edge=0, u_value=3.0, window_fraction=0.3, window_u_value=5.5),
        "  - " + inline(edge=2, u_value=3.0, window_fraction=0.3, window_u_value=5.5),
        "outdoor_c: 33",
        "rh_pct: 60",
        "met: 1.2",
        "clo: 0.5",
        "scenario: {outdoor_air_fraction: 0.1}  # recirculating [Zhou19]",
        "scenarios:  # the climate control holds 24 °C, solving the supply temperature",
        "  parked-sun: {sun_w_m2: 900, sun_altitude_deg: 60, sun_azimuth_deg: 270,",
        "               speed_kmh: 0, target_room_c: 24}",
        "  driving: {sun_w_m2: 700, sun_altitude_deg: 60, sun_azimuth_deg: 270,",
        "            speed_kmh: 50, target_room_c: 24}",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    """Write both templates into rooms/templates/."""
    folder = Path(__file__).resolve().parent.parent / "rooms" / "templates"
    for name, text in (
        ("city-bus", bus()),
        ("mrt-car", mrt_car()),
        ("small-car", small_car()),
    ):
        path = folder / f"{name}.yaml"
        path.write_text(text)
        print(f"Wrote {path}")


if __name__ == "__main__":
    main()
