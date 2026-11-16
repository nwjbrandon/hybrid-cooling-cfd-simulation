"""Expand pattern items in room files into many placed objects.

A list item `{pattern: {...}, item: {...}}` becomes one copy of `item` per
position. Each copy gets a `centre` and an indexed `name` (`Diffuser 1-3`), so
it can be overridden or removed by name. Kinds:

- `grid: [nx, ny]`, `spacing: [sx, sy]`, `origin: [x, y, z]`: nx by ny copies,
  the first at `origin`; named `NAME i-j`.
- `line: n`, `spacing: d`, `direction: [dx, dy, dz]` (default +x), `origin`:
  n copies along a direction; named `NAME k`.
- `rows: n`, `seats_per_row: m`, `row_pitch`, `seat_pitch`, `origin`, optional
  `aisle_after: a` and `aisle_width` (default one seat pitch): seating with
  seats along x and rows along y, and a gap after every `a` seats; named
  `NAME row-seat`.
- `along_wall: edge`, `count: n`, `z`, optional `inset` (metres into the
  room): n copies evenly spaced along a footprint edge; named `NAME k`.
- `fill: density` (items per m²) or `spacing: d`, `z`, optional `area:
  [[x0, y0], [x1, y1]]` (default the footprint's bounds): a square grid of
  copies that fall inside the footprint; named `NAME k`.
"""

import math
from typing import Any

from simulation.room import Point, point_in_polygon

MAX_ITEMS = 5000


class PatternError(ValueError):
    """A pattern that can't be expanded."""


def expand(
    pattern: dict[str, Any], item: dict[str, Any], default_name: str, footprint: list
) -> list[dict[str, Any]]:
    """Return the copies of `item` a pattern places.

    Raises:
        PatternError: The pattern is unknown, malformed or too big.
    """
    name = item.get("name") or pattern.get("name") or default_name
    placements = _placements(pattern, footprint)
    if len(placements) > MAX_ITEMS:
        raise PatternError(
            f"pattern makes {len(placements)} items; the limit is {MAX_ITEMS}"
        )
    return [
        {**item, "name": f"{name} {label}", "centre": [round(c, 6) for c in centre]}
        for label, centre in placements
    ]


def _placements(
    pattern: dict[str, Any], footprint: list
) -> list[tuple[str, tuple[float, float, float]]]:
    kinds = [k for k in ("grid", "line", "rows", "along_wall", "fill") if k in pattern]
    if len(kinds) != 1:
        raise PatternError(
            "a pattern needs exactly one of grid, line, rows, along_wall, fill"
        )
    try:
        return {
            "grid": _grid,
            "line": _line,
            "rows": _rows,
            "along_wall": _along_wall,
            "fill": _fill,
        }[kinds[0]](pattern, footprint)
    except (KeyError, TypeError, IndexError) as error:
        raise PatternError(
            f"{kinds[0]} pattern is missing or has a bad {error}"
        ) from error


def _origin(pattern: dict[str, Any]) -> tuple[float, float, float]:
    origin = pattern.get("origin", [0, 0, 0])
    if len(origin) == 2:
        origin = [*origin, pattern.get("z", 0)]
    return float(origin[0]), float(origin[1]), float(origin[2])


def _count(value: Any, what: str) -> int:
    count = int(value)
    if count < 1 or count != value:
        raise PatternError(f"{what} must be a whole number of at least 1")
    return count


def _grid(pattern: dict[str, Any], _: list) -> list:
    nx, ny = (_count(n, "grid") for n in pattern["grid"])
    sx, sy = (float(s) for s in pattern["spacing"])
    x0, y0, z0 = _origin(pattern)
    return [
        (f"{i + 1}-{j + 1}", (x0 + i * sx, y0 + j * sy, z0))
        for j in range(ny)
        for i in range(nx)
    ]


def _line(pattern: dict[str, Any], _: list) -> list:
    n = _count(pattern["line"], "line")
    spacing = float(pattern["spacing"])
    dx, dy, dz = (float(d) for d in pattern.get("direction", [1, 0, 0]))
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length == 0:
        raise PatternError("line direction can't be zero")
    x0, y0, z0 = _origin(pattern)
    step = spacing / length
    return [
        (f"{k + 1}", (x0 + k * dx * step, y0 + k * dy * step, z0 + k * dz * step))
        for k in range(n)
    ]


def _rows(pattern: dict[str, Any], _: list) -> list:
    rows = _count(pattern["rows"], "rows")
    seats = _count(pattern["seats_per_row"], "seats_per_row")
    row_pitch = float(pattern["row_pitch"])
    seat_pitch = float(pattern["seat_pitch"])
    aisle_after = int(pattern.get("aisle_after", 0))
    aisle_width = float(pattern.get("aisle_width", seat_pitch))
    x0, y0, z0 = _origin(pattern)
    placements = []
    for r in range(rows):
        for s in range(seats):
            aisles = s // aisle_after if aisle_after > 0 else 0
            x = x0 + s * seat_pitch + aisles * aisle_width
            placements.append((f"{r + 1}-{s + 1}", (x, y0 + r * row_pitch, z0)))
    return placements


def _along_wall(pattern: dict[str, Any], footprint: list) -> list:
    edge = int(pattern["along_wall"])
    if not 0 <= edge < len(footprint):
        raise PatternError(f"footprint edge {edge} doesn't exist")
    n = _count(pattern["count"], "count")
    (x1, y1), (x2, y2) = footprint[edge], footprint[(edge + 1) % len(footprint)]
    length = math.hypot(x2 - x1, y2 - y1)
    inset = float(pattern.get("inset", 0))
    # The inward normal: the footprint may run either way round.
    nx, ny = (y1 - y2) / length, (x2 - x1) / length
    mid = ((x1 + x2) / 2 + nx * 0.01, (y1 + y2) / 2 + ny * 0.01)
    if not point_in_polygon(mid[0], mid[1], footprint):
        nx, ny = -nx, -ny
    z = float(pattern.get("z", 0))
    return [
        (
            f"{k + 1}",
            (
                x1 + (x2 - x1) * (k + 0.5) / n + nx * inset,
                y1 + (y2 - y1) * (k + 0.5) / n + ny * inset,
                z,
            ),
        )
        for k in range(n)
    ]


def _fill(pattern: dict[str, Any], footprint: list[Point]) -> list:
    if "spacing" in pattern:
        spacing = float(pattern["spacing"])
    else:
        density = float(pattern["fill"])
        if density <= 0:
            raise PatternError("fill density must be above 0")
        spacing = 1 / math.sqrt(density)
    if spacing <= 0:
        raise PatternError("fill spacing must be above 0")
    if "area" in pattern:
        (ax0, ay0), (ax1, ay1) = pattern["area"]
    else:
        xs, ys = [p[0] for p in footprint], [p[1] for p in footprint]
        ax0, ay0, ax1, ay1 = min(xs), min(ys), max(xs), max(ys)
    nx = max(1, int((ax1 - ax0) / spacing))
    ny = max(1, int((ay1 - ay0) / spacing))
    if nx * ny > MAX_ITEMS:
        raise PatternError(f"fill makes over {MAX_ITEMS} items")
    # Centre the grid in the area, so the margins match on both sides.
    x_start = ax0 + ((ax1 - ax0) - (nx - 1) * spacing) / 2
    y_start = ay0 + ((ay1 - ay0) - (ny - 1) * spacing) / 2
    z = float(pattern.get("z", 0))
    points = [
        (x_start + i * spacing, y_start + j * spacing)
        for j in range(ny)
        for i in range(nx)
    ]
    inside = [p for p in points if point_in_polygon(p[0], p[1], footprint)]
    return [(f"{k + 1}", (x, y, z)) for k, (x, y) in enumerate(inside)]
