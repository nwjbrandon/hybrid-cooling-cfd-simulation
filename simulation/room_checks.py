"""Warn about room layouts that are valid but probably wrong.

The `Room` model rejects what can't be simulated. These checks catch what can
be simulated but is likely a mistake, before anyone waits for a run:

- a diffuser or grille that reaches past the walls (zones of people, lights
  and equipment may: only their air cells inside the room are used);
- a diffuser or grille that isn't on the floor, ceiling, a wall or an obstacle;
- two diffusers closer than 0.5 m;
- a people group entirely inside an obstacle, which leaves its heat no air;
- a mesh preset over the cell budget.

Flow balance between supplies and returns, and openings on internal walls,
join these when returns get design flows and openings exist (PRs 3 and 8).
"""

import math
from dataclasses import dataclass

from simulation.case.mesh_grid import grid_for_room
from simulation.room import Placed, Room, on_or_inside

MIN_DIFFUSER_GAP_M = 0.5
SURFACE_TOLERANCE_M = 0.05
CELL_BUDGET = 3_000_000
"""Cells above which a preset is flagged: published terminal studies use about 3 M."""


@dataclass(frozen=True)
class Warning:
    """A likely mistake: what it is, and the object it's about (if any)."""

    message: str
    item: str | None = None
    list_name: str | None = None
    index: int | None = None


def check_room(room: Room) -> list[Warning]:
    """Return every warning for a room, in the order of the checks above."""
    return [
        *_past_walls(room),
        *_off_surface(room),
        *_crowded_diffusers(room),
        *_people_in_obstacles(room),
        *_over_budget(room),
    ]


def _items(room: Room) -> list[tuple[str, int, Placed]]:
    lists = ("supplies", "returns")
    return [
        (name, index, item)
        for name in lists
        for index, item in enumerate(getattr(room, name))
    ]


def _past_walls(room: Room) -> list[Warning]:
    warnings = []
    for list_name, index, item in _items(room):
        (x0, y0, _), (x1, y1, _) = item.bounds()
        corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if not all(on_or_inside(x, y, room.footprint, 0.02) for x, y in corners):
            warnings.append(
                Warning(
                    f"{item.name} reaches past the walls", item.name, list_name, index
                )
            )
    return warnings


def _off_surface(room: Room) -> list[Warning]:
    warnings = []
    for list_name in ("supplies", "returns"):
        for index, item in enumerate(getattr(room, list_name)):
            if not _on_surface(room, item):
                warnings.append(
                    Warning(
                        f"{item.name} isn't on the floor, ceiling or a wall",
                        item.name,
                        list_name,
                        index,
                    )
                )
    return warnings


def _on_surface(room: Room, item: Placed) -> bool:
    x, y, z = item.centre
    if abs(z) <= SURFACE_TOLERANCE_M or abs(z - room.height_m) <= SURFACE_TOLERANCE_M:
        return True
    points = room.footprint
    if any(
        _distance_to_edge((x, y), points[i], points[(i + 1) % len(points)])
        <= SURFACE_TOLERANCE_M
        for i in range(len(points))
    ):
        return True
    for cut in room.body:
        # A car's dashboard, firewall and window rakes are surfaces too.
        if cut.plane == "xz":
            point, across = (x, z), y
        else:
            point, across = (y, z), x
        if cut.extent is not None and not cut.extent[0] <= across <= cut.extent[1]:
            continue
        outline = cut.polygon
        if any(
            _distance_to_edge(point, outline[i], outline[(i + 1) % len(outline)])
            <= SURFACE_TOLERANCE_M
            for i in range(len(outline))
        ):
            return True
    section = room.section or []
    # A cabin's lining, bins and crown are its walls (part 14).
    if any(
        _distance_to_edge((y, z), section[i], section[(i + 1) % len(section)])
        <= SURFACE_TOLERANCE_M
        for i in range(len(section))
    ):
        return True
    # An obstacle's or slab's face counts too: under-seat supply on a tier, a
    # grille in a counter, a diffuser under a level.
    return any(_on_obstacle(item.centre, o.bounds()) for o in room.solids())


def _on_obstacle(point: tuple, bounds: tuple) -> bool:
    """Return whether a point lies on one of a box's faces."""
    low, high = bounds
    inside = [
        low[a] - SURFACE_TOLERANCE_M <= point[a] <= high[a] + SURFACE_TOLERANCE_M
        for a in range(3)
    ]
    on_face = [
        min(abs(point[a] - low[a]), abs(point[a] - high[a])) <= SURFACE_TOLERANCE_M
        for a in range(3)
    ]
    return all(inside) and any(on_face)


def _distance_to_edge(
    p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]
) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    share = 0.0 if length == 0 else ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length
    share = min(1.0, max(0.0, share))
    return math.hypot(p[0] - (a[0] + share * dx), p[1] - (a[1] + share * dy))


def _crowded_diffusers(room: Room) -> list[Warning]:
    warnings = []
    # Gaspers are personal outlets of under 1 L/s: their jets don't merge to matter.
    supplies = [(i, s) for i, s in enumerate(room.supplies) if not s.gasper]
    for k, (i, first) in enumerate(supplies):
        for _, second in supplies[k + 1 :]:
            gap = _gap(first, second)
            if gap < MIN_DIFFUSER_GAP_M:
                warnings.append(
                    Warning(
                        f"{first.name} and {second.name} are {gap:.2f} m apart "
                        f"(under {MIN_DIFFUSER_GAP_M} m); their jets will merge",
                        first.name,
                        "supplies",
                        i,
                    )
                )
    return warnings


def _gap(first: Placed, second: Placed) -> float:
    """Return the clear distance between two boxes (0 when they overlap)."""
    (a0, a1), (b0, b1) = first.bounds(), second.bounds()
    gaps = [max(0.0, b0[k] - a1[k], a0[k] - b1[k]) for k in range(3)]
    return math.sqrt(sum(g * g for g in gaps))


def _people_in_obstacles(room: Room) -> list[Warning]:
    warnings = []
    for index, group in enumerate(room.people):
        for obstacle in room.obstacles:
            low, high = obstacle.bounds()
            group_low, group_high = group.bounds()
            if all(
                low[k] <= group_low[k] and group_high[k] <= high[k] for k in range(3)
            ):
                warnings.append(
                    Warning(
                        f"{group.name} is inside {obstacle.name}, "
                        "so its heat has no air",
                        group.name,
                        "people",
                        index,
                    )
                )
    return warnings


def _over_budget(room: Room) -> list[Warning]:
    warnings = []
    for preset in ("coarse", "medium", "fine", "facility"):
        cells = grid_for_room(room, preset).cell_count
        if cells > CELL_BUDGET:
            warnings.append(
                Warning(
                    f"the {preset} mesh has {cells:,} cells, over the "
                    f"{CELL_BUDGET:,} budget for one machine"
                )
            )
    return warnings
