"""Write the cabin-section templates (part 14): narrow-body and wide-body, 4 rows.

    uv run python scripts/cabin_templates.py

The cross-sections are drawn from the plan's widths (narrow-body 3-3 about
3.5-3.7 m, wide-body 3-3-3 about 5.6-5.9 m, seat pitch 0.76-0.81 m), which the
plan marks as recalled, not checked: confirm against the makers' airport
planning documents before relying on them. Everything else is typical, not
measured: about 10 L/s a passenger through slot diffusers on the bins' inboard
faces [Zaparoli03, ZhangZ09], returns low on both sidewalls [NRC02], one gasper
of 0.66 L/s under the bins over the window and middle seats [You17], 75 W
passengers [Liu13].
"""

from pathlib import Path

PITCH_M = 0.79
ROWS = 4
SEAT_W_M = 0.45
HEIGHT_M = 2.2
SLOT_C = 18.0
LITRES_PER_PASSENGER = 10.0
GASPER_M3_H = round(0.66 * 3.6, 2)
LETTERS = "ABCDEFGHJK"


def inline(**fields: object) -> str:
    """Return a flow-style YAML mapping on one line."""
    return "{" + ", ".join(f"{k}: {_value(v)}" for k, v in fields.items()) + "}"


def _value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_value(v) for v in value) + "]"
    if isinstance(value, float):
        return f"{round(value, 3):g}"
    return str(value)


def half_section(width: float, bin_depth: float) -> list[tuple[float, float]]:
    """Return the left half of the cross-section, (y, z), floor to crown."""
    return [
        (0.30, 0.0),
        (0.30, 0.30),
        (0.10, 0.70),
        (0.05, 1.20),
        (0.15, 1.55),
        (bin_depth, 1.60),
        (bin_depth, 1.95),
        (bin_depth + 0.30, 2.15),
        (width / 2, 2.15),
    ]


def section(width: float, bin_depth: float) -> list[tuple[float, float]]:
    """Return the whole cross-section, symmetric about the centre line."""
    left = half_section(width, bin_depth)
    right = [(round(width - y, 3), z) for y, z in reversed(left[:-1])]
    return [*left, *right]


def blocks(width: float, layout: list[int], aisle: float) -> list[float]:
    """Return the left edge of each seat block across the cabin."""
    seats = sum(layout) * SEAT_W_M + (len(layout) - 1) * aisle
    y = (width - seats) / 2
    edges = []
    for count in layout:
        edges.append(round(y, 3))
        y += count * SEAT_W_M + aisle
    return edges


def cabin_text(
    name: str, width: float, layout: list[int], aisle: float, bin_depth: float
) -> str:
    """Return a cabin template's YAML."""
    length = round(ROWS * PITCH_M, 3)
    edges = blocks(width, layout, aisle)
    passengers = sum(layout) * ROWS
    flow = round(passengers * LITRES_PER_PASSENGER * 3.6)
    seats = "-".join(map(str, layout))
    lines = [
        "# yaml-language-server: $schema=../room.schema.json",
        f"# Written by scripts/cabin_templates.py: {name} cabin, {ROWS} rows.",
        "# Widths from the plan's recalled ranges (part 14): confirm against the",
        "# makers' airport planning documents. Loads and flows typical, not measured.",
        f"id: template-{name}",
        f"name: {name.replace('-', ' ').capitalize()} cabin section",
        "description: >-",
        f"  {ROWS} rows of a {seats} cabin, {width} m wide, repeating along the",
        "  fuselage (periodic ends). Slot diffusers on the bins, returns low on the",
        "  sidewalls, a gasper under the bins over the window and middle seats.",
        "  Invented for the demo.",
        "kind: cabin",
        "periodic: true",
        f"footprint: {_value([[0, 0], [length, 0], [length, width], [0, width]])}",
        f"height_m: {HEIGHT_M}",
        "section:  # (y, z): floor, sidewall, bins, crown",
        f"  {_value([list(p) for p in section(width, bin_depth)])}",
        "supplies:  # 10 L/s a passenger through two slots; gaspers off by default",
    ]
    for side, y in (("left", bin_depth), ("right", round(width - bin_depth, 3))):
        slot = inline(
            name=f"Slot {side}",
            kind="slot",
            centre=[length / 2, y, 1.85],
            size=[length, 0, 0.1],
            flow_m3_h=flow / 2,
            temperature_c=SLOT_C,
            throw_m=1.5,
        )
        lines.append(f"  - {slot}")
    for row in range(ROWS):
        x = round((row + 0.5) * PITCH_M, 3)
        for block, count in zip(edges, layout, strict=True):
            for seat in range(count):
                y = round(block + (seat + 0.5) * SEAT_W_M, 3)
                if bin_depth - 0.05 < y < width - bin_depth + 0.05:
                    continue  # no bin overhead (aisle and centre seats): none here
                under = (
                    min(max(y, 0.2), bin_depth - 0.05)
                    if y < width / 2
                    else max(min(y, width - 0.2), width - bin_depth + 0.05)
                )
                gasper = inline(
                    name=f"Gasper {row + 1}-{y:g}",
                    kind="nozzle",
                    gasper=True,
                    centre=[x, round(under, 3), 1.6],
                    size=[0.05, 0.05, 0],
                    flow_m3_h=GASPER_M3_H,
                    temperature_c=SLOT_C,
                    throw_m=1.0,
                )
                lines.append(f"  - {gasper}")
    lines.append("returns:  # floor level on both sidewalls, the full length")
    for side, y in (("left", 0.3), ("right", round(width - 0.3, 3))):
        grille = inline(
            name=f"Return {side}", centre=[length / 2, y, 0.15], size=[length, 0, 0.2]
        )
        lines.append(f"  - {grille}")
    lines.append("obstacles:  # seat pans and backs, per block of seats")
    people = []
    for row in range(ROWS):
        x0 = row * PITCH_M
        for k, (block, count) in enumerate(zip(edges, layout, strict=True)):
            wide = round(count * SEAT_W_M, 3)
            y = round(block + wide / 2, 3)
            block_name = f"{row + 1}{'ABC'[k]}"
            pan = inline(
                name=f"Seats {block_name}",
                centre=[x0 + 0.35, y, 0.35],
                size=[0.45, wide, 0.2],
            )
            back = inline(
                name=f"Backs {block_name}",
                centre=[x0 + 0.6, y, 0.8],
                size=[0.08, wide, 0.7],
            )
            lines += [f"  - {pan}", f"  - {back}"]
            for seat in range(count):
                letter = LETTERS[sum(layout[:k]) + seat]
                person = inline(
                    name=f"Seat {row + 1}{letter}",
                    centre=[x0 + 0.35, block + (seat + 0.5) * SEAT_W_M, 0.65],
                    size=[0.4, 0.4, 1.3],
                    count=1,
                    posture="seated",
                )
                people.append(f"  - {person}")
    lines += ["people:  # one seated passenger in every seat", *people]
    lines += [
        "heat_sources:  # a hot lining and floor at the gate (0 W: set by a snapshot)",
        "  - "
        + inline(
            name="Crown lining",
            kind="equipment",
            centre=[length / 2, width / 2, 2.05],
            size=[length, round(width - 2 * bin_depth - 0.2, 3), 0.1],
            watts=0,
        ),
        "  - "
        + inline(
            name="Floor",
            kind="equipment",
            centre=[length / 2, width / 2, 0.05],
            size=[length, round(width - 0.8, 3), 0.1],
            watts=0,
        ),
    ]
    lines += [
        "outdoor_c: 30",
        "rh_pct: 40",
        "met: 1.0",
        "clo: 0.7",
        "scenarios:",
        "  cruise: {cabin_pressure_kpa: 75, rh_pct: 15}  # 2,440 m cabin [NRC02]",
        "  cruise-gaspers: {cabin_pressure_kpa: 75, rh_pct: 15, gaspers_on: true}",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    """Write both templates into rooms/templates/."""
    folder = Path(__file__).resolve().parent.parent / "rooms" / "templates"
    for name, width, layout, aisle, bin_depth in (
        ("narrow-body", 3.6, [3, 3], 0.5, 1.0),
        ("wide-body", 5.8, [3, 3, 3], 0.45, 1.0),
    ):
        path = folder / f"cabin-{name}.yaml"
        path.write_text(cabin_text(name, width, layout, aisle, bin_depth))
        print(f"Wrote {path}")


if __name__ == "__main__":
    main()
