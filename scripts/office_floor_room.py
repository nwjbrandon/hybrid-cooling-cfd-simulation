"""Write rooms/office-floor.yaml: the duct segments are too many to type by hand.

uv run python scripts/office_floor_room.py > rooms/office-floor.yaml
"""

# The YAML lines are written as they will read, so long lines and multiplication signs stay.
# ruff: noqa: E501, RUF001

import math
import sys

COLS = [2.5, 7.5, 12.5, 17.5, 22.5]
ROWS = [3, 9, 15, 21, 27]
FLOW = 270


def g(v):
    """Return a number as YAML writes it."""
    return f"{v:g}"


def octagon(x, y, r=0.3):
    """Return a round column of radius r as an octagon in flow style."""
    pts = [
        (
            round(x + r * math.cos(math.pi / 8 + k * math.pi / 4), 3),
            round(y + r * math.sin(math.pi / 8 + k * math.pi / 4), 3),
        )
        for k in range(8)
    ]
    return "[" + ", ".join(f"[{g(a)}, {g(b)}]" for a, b in pts) + "]"


def ducts(side, name, fan_x, cols):
    """Return one unit's system entry: a main along y = 15 and branches."""
    # Main along y = 15 from the riser at the core, branches north and south per column.
    out = [f"  - name: {name}", "    supply_c: 14", "    ducts:", "      segments:"]
    seg = out.append
    prev, prev_x = "fan", fan_x
    order = sorted(cols, key=lambda c: abs(c - fan_x))
    sizes = ["[0.8, 0.5]", "[0.7, 0.45]", "[0.6, 0.4]", "[0.5, 0.35]", "[0.4, 0.3]"]
    for k, x in enumerate(order):
        i = cols.index(x) + 1
        node = f"{side}m{i}"
        fit = "" if prev == "fan" else ", fittings: [{kind: tee_straight, k: 0.2}]"
        seg(
            f"        - {{from: {prev}, to: {node}, length_m: {g(abs(x - prev_x))}, size: {sizes[k]}{fit}}}"
        )
        drop = "fittings: [{kind: tee_branch, k: 1.0}, {kind: diffuser, k: 1.5}]"
        seg(
            f"        - {{from: {node}, to: {name.split()[1]} diffuser {i}-3, length_m: 1, diameter_m: 0.2, terminal: true, {drop}}}"
        )
        for arm, (near, far) in (("n", (4, 5)), ("s", (2, 1))):
            branch = f"{node}{arm}"
            seg(
                f"        - {{from: {node}, to: {branch}, length_m: 6, diameter_m: 0.25, fittings: [{{kind: tee_branch, k: 1.0}}]}}"
            )
            seg(
                f"        - {{from: {branch}, to: {name.split()[1]} diffuser {i}-{near}, length_m: 0.5, diameter_m: 0.2, terminal: true, {drop}}}"
            )
            seg(
                f"        - {{from: {branch}, to: {name.split()[1]} diffuser {i}-{far}, length_m: 6, diameter_m: 0.2, terminal: true, fittings: [{{kind: tee_straight, k: 0.2}}, {{kind: bend, k: 0.3}}, {{kind: diffuser, k: 1.5}}]}}"
            )
        prev, prev_x = node, x
    return out


east_cols = [27.5, 32.5, 37.5, 42.5, 47.5]
lines = """# yaml-language-server: $schema=room.schema.json
# Invented for the demo from typical layouts (part 07): sizes, loads, flows and duct sizes are
# typical values, not measured. 10 m² a person; 7 W/m² LED lights; 60 W a desk; ceiling 4-way
# diffusers at about 30 m² each; supply at 14 °C. Two air-handling units, one a half, each
# with a main duct along the middle that steps down away from the riser at the core and
# branches north and south: an uneven split on purpose. Fitting K are textbook-typical.
# Written by scripts/office_floor_room.py (the duct segments are many); edit either.
id: office-floor
name: Office floor, open plan
description: >-
  A 50 × 30 × 3.2 m open-plan office floor around a lift and stair core, with round columns,
  24 desk clusters of six and 50 ceiling diffusers on two air-handling units, each with its
  own duct network. Diffusers fed straight off a main get more than their share and those at
  the ends of the branches less. Invented for the demo.
footprint: [[0, 0], [50, 0], [50, 30], [0, 30]]
height_m: 3.2
systems:
""".splitlines()
lines += ducts("w", "AHU West", 23, COLS)
lines += ducts("e", "AHU East", 27, east_cols)
lines += [
    "supplies:  # 50 × 270 m³/h = 13,500 m³/h: about 45 kW sensible at a 10 K rise"
]
for name, origin in (("West diffuser", 2.5), ("East diffuser", 27.5)):
    system = "AHU " + name.split()[0]
    lines += [
        f"  - pattern: {{grid: [5, 5], spacing: [5, 6], origin: [{g(origin)}, 3, 3.2]}}",
        f"    item: {{name: {name}, size: [0.6, 0.6, 0], flow_m3_h: {FLOW}, temperature_c: 14, system: {system}}}",
    ]
lines += [
    "returns:  # ceiling grilles round the core",
    "  - {name: Return SW, centre: [21.5, 12, 3.2], size: [1.2, 0.6, 0]}",
    "  - {name: Return NW, centre: [21.5, 18, 3.2], size: [1.2, 0.6, 0]}",
    "  - {name: Return SE, centre: [28.5, 12, 3.2], size: [1.2, 0.6, 0]}",
    "  - {name: Return NE, centre: [28.5, 18, 3.2], size: [1.2, 0.6, 0]}",
    "obstacles:",
    "  - name: Core  # lifts, stairs and toilets: an L in plan, full height",
    "    polygon: [[23, 10.5], [27, 10.5], [27, 19.5], [25.5, 19.5], [25.5, 17], [23, 17]]",
    "    z_m: [0, 3.2]",
]
for x in (7.5, 17.5, 32.5, 42.5):
    for y in (10.5, 19.5):
        lines.append(
            f"  - {{name: Column {g(x)}-{g(y)}, polygon: {octagon(x, y)}, z_m: [0, 3.2]}}"
        )
lines.append("components:  # 24 clusters of six desks: 144 people")
k = 0
for x in (5, 10, 15, 20, 30, 35, 40, 45):
    for y in (6, 15, 24):
        if 22 < x < 28 and 9 < y < 21:
            continue
        k += 1
        lines.append(
            f"  - {{model: desk-cluster-6, name: Cluster {k}, at: [{g(x)}, {g(y)}]}}"
        )
lines += [
    "heat_sources:",
    "  - {name: Lights west, kind: lights, subtype: led, centre: [11.5, 15, 3.1], size: [22, 28, 0.1], watts: 4300}  # 7 W/m²",
    "  - {name: Lights east, kind: lights, subtype: led, centre: [38.5, 15, 3.1], size: [22, 28, 0.1], watts: 4300}",
    "external_walls:  # Singapore: west sun is the worst",
    "  - {edge: 0, window_fraction: 0.5, solar_w: 4000}",
    "  - {edge: 1, window_fraction: 0.5, solar_w: 2400}",
    "  - {edge: 2, window_fraction: 0.5, solar_w: 3000}",
    "  - {edge: 3, window_fraction: 0.5, solar_w: 6000}",
    "clo: 0.7  # Singapore office attire [Schiavon17]",
    "scenarios:",
    "  west-ahu-warm: {room: {systems: {set: {AHU West: {supply_c: 16}}}}}",
    "  half-occupied: {people: 72}",
]
sys.stdout.write("\n".join(lines) + "\n")
