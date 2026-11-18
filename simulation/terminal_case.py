"""Level C of the terminal: the whole terminal as one CFD case (part 08).

The spaces are joined into one room: its footprint is the union of theirs,
each space's objects are moved to terminal coordinates and named after their
space, a block of solid fills the volume over any space lower than the
tallest, and every wall two spaces share is a partition (a baffle) with a gap
at each paired opening, narrowed to its open share. Doors to outdoors stay
openings. The same graded mesh, solver and post-processing then run on it, and
each space is a region whose comfort is reported on its own, to compare with
the network.

An external wall's U-values are rescaled because the merged room is as tall
as the tallest space: the glazing and opaque areas stay the space's own.

A space must use its room as the file sets it, apart from the supply
temperature (its system), the people and the outdoor air; ducted rooms and
rooms with systems wait for a later PR. Levels keep their own outline (the
space's, when the room gives none).

Spaces on several storeys (one standing over another) are joined over the plan
cells of `terminal_levels`: the union of the cells is the footprint, each cell
is solid at the heights no space stands at (the floors between storeys, and
the volume over a low space or under a raised one), a partition stands on each
cell edge between two spaces over the heights both have, and an outline edge
with several spaces over it takes all their walls, by area.
"""

import math
from collections import defaultdict
from itertools import pairwise

from simulation.room import (
    ExternalWall,
    Gap,
    Level,
    Obstacle,
    Opening,
    Partition,
    Point,
    Region,
    Room,
)
from simulation.terminal import ResolvedTerminal, TerminalError
from simulation.terminal_levels import (
    PlanCells,
    Stack,
    plan_cells,
    rectilinear,
    stacked,
)

NAMED_LISTS = ("supplies", "returns", "fans", "obstacles", "people", "heat_sources")
SCENARIO_FIXED = (
    "supply_flow_m3_h",
    "fans_on",
    "fan_flow_m3_h",
    "lights_w",
    "equipment_w",
)
DIGITS = 6


def terminal_room(terminal: ResolvedTerminal) -> Room:
    """Return the whole terminal as one room.

    Raises:
        TerminalError: A space can't join (ducts, systems, a changed scenario),
            or the spaces don't form one connected outline.
    """
    problems: list[str] = []
    spaces = terminal.terminal.spaces
    tops = {s.id: s.origin[2] + terminal.rooms[s.id].height_m for s in spaces}
    height = max(tops.values())
    outlines = {s.id: _world_outline(terminal.rooms[s.id], s.origin) for s in spaces}
    cells = plan_cells(
        [Stack(s.id, outlines[s.id], s.origin[2], tops[s.id]) for s in spaces]
    )
    data: dict[str, list] = {key: [] for key in NAMED_LISTS}
    levels: list[Level] = []
    for space in spaces:
        room = terminal.rooms[space.id]
        _check_space(terminal, space.id, problems)
        moved = _moved(room, space.origin, space.id, terminal)
        for key in NAMED_LISTS:
            data[key].extend(moved[key])
        levels.extend(_moved_levels(room, space.origin, space.id, outlines[space.id]))
    if stacked(cells):
        crooked = [i for i, o in outlines.items() if not rectilinear(o)]
        if crooked:
            raise TerminalError(
                [
                    "spaces stand on one another, so every outline must run along x "
                    f"and y: {', '.join(crooked)} doesn't"
                ]
            )
        footprint, owners = stacked_outline(cells)
        data["obstacles"].extend(stacked_solids(cells, height))
        partitions = _stacked_partitions(terminal, cells)
        walls = _stacked_external_walls(terminal, footprint, owners, height)
    else:
        footprint, shared, single = union_outline(outlines)
        for space in spaces:
            z0, top = space.origin[2], tops[space.id]
            if top < height - 1e-6:
                data["obstacles"].append(
                    Obstacle(
                        name=f"{space.id}: above",
                        polygon=outlines[space.id],
                        z_m=(top, height),
                    )
                )
            if z0 > 1e-6:
                data["obstacles"].append(
                    Obstacle(
                        name=f"{space.id}: below",
                        polygon=outlines[space.id],
                        z_m=(0.0, z0),
                        walkable=True,
                    )
                )
        partitions = _partitions(terminal, shared)
        walls = _external_walls(terminal, footprint, single, height, tops)
    if problems:
        raise TerminalError(problems)
    rooms = [terminal.rooms[s.id] for s in spaces]
    largest = max(rooms, key=lambda r: r.floor_area_m2())
    return Room(
        id=f"{terminal.terminal.id}-whole",
        name=f"{terminal.terminal.name} (whole terminal)",
        description=f"{len(spaces)} spaces of {terminal.terminal.name} in one case.",
        footprint=footprint,
        height_m=height,
        **data,
        levels=levels,
        external_walls=walls,
        openings=_outdoor_openings(terminal),
        partitions=partitions,
        regions=[
            Region(name=s.id, polygon=outlines[s.id], z_m=(s.origin[2], tops[s.id]))
            for s in spaces
        ],
        semi_outdoor=any(r.semi_outdoor for r in rooms),
        outdoor_c=terminal.outdoor_c,
        rh_pct=largest.rh_pct,
        met=largest.met,
        clo=largest.clo,
    )


def _check_space(terminal: ResolvedTerminal, space_id: str, problems: list[str]):
    room = terminal.rooms[space_id]
    if room.ducts or room.systems:
        problems.append(f"{space_id}: rooms with ducts or systems can't join yet")
    base = room.default_scenario()
    scenario = terminal.scenarios[space_id]
    changed = [
        f
        for f in SCENARIO_FIXED
        if not math.isclose(getattr(base, f), getattr(scenario, f), abs_tol=1e-9)
    ]
    if changed:
        problems.append(
            f"{space_id}: its scenario changes {', '.join(changed)}; the whole "
            "terminal runs each room as its file sets it"
        )


def _world_outline(room: Room, origin) -> list[Point]:
    return [
        (round(x + origin[0], DIGITS), round(y + origin[1], DIGITS))
        for x, y in room.footprint
    ]


def _moved(room: Room, origin, space_id: str, terminal: ResolvedTerminal) -> dict:
    """Return the space's objects in terminal coordinates, named after the space."""
    dx, dy, dz = origin
    scenario = terminal.scenarios[space_id]
    base = room.default_scenario()
    supply_shift = scenario.supply_c - base.supply_c
    people_scale = scenario.people / base.people if base.people > 0 else 1.0
    data = room.model_dump()
    out: dict[str, list] = {}
    for key in NAMED_LISTS:
        items = []
        for item in data[key]:
            item = _shift(item, dx, dy, dz)
            item["name"] = f"{space_id}: {item['name']}"
            if key == "supplies":
                item["temperature_c"] += supply_shift
            if key == "people":
                item["count"] *= people_scale
                if item.get("density_per_m2") is not None:
                    item["density_per_m2"] *= people_scale
            items.append(item)
        out[key] = items
    return out


def _moved_levels(room: Room, origin, space_id: str, outline) -> list[Level]:
    """Return the space's levels in terminal coordinates, over its own outline."""
    dx, dy, dz = origin
    return [
        level.model_copy(
            update={
                "name": f"{space_id}: {level.name}",
                "z_m": level.z_m + dz,
                "outline": (
                    [(x + dx, y + dy) for x, y in level.outline]
                    if level.outline
                    else outline
                ),
                "voids": [[(x + dx, y + dy) for x, y in v] for v in level.voids],
            }
        )
        for level in room.levels
    ]


def _shift(item: dict, dx: float, dy: float, dz: float) -> dict:
    item = dict(item)
    if item.get("centre") is not None:
        x, y, z = item["centre"]
        item["centre"] = (x + dx, y + dy, z + dz)
    for key in ("polygon", "layout"):
        if item.get(key):
            item[key] = [(x + dx, y + dy) for x, y in item[key]]
    if item.get("holes"):
        item["holes"] = [[(x + dx, y + dy) for x, y in hole] for hole in item["holes"]]
    if item.get("z_m") is not None:
        low, high = item["z_m"]
        item["z_m"] = (low + dz, high + dz)
    return item


def _key(p) -> tuple[float, float]:
    return (round(p[0], DIGITS), round(p[1], DIGITS))


def _ccw(polygon: list[Point]) -> list[Point]:
    twice = sum(
        x1 * y2 - x2 * y1
        for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1], strict=True)
    )
    return polygon if twice > 0 else polygon[::-1]


def _on_segment(p, a, b) -> bool:
    cross = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    if abs(cross) > 1e-6:
        return False
    dot = (p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])
    return 1e-9 < dot < (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 - 1e-9


def union_outline(
    outlines: dict[str, list[Point]],
) -> tuple[list[Point], list[tuple[Point, Point, str, str]], list[str]]:
    """Return the union's outline, the shared segments and each outline edge's space.

    The spaces must not overlap and must join into one outline without holes.
    Every edge is split at the other spaces' corners on it; a segment two
    spaces both have (in opposite directions) is shared, the rest is outline.

    Raises:
        TerminalError: The spaces form more than one outline, or a hole.
    """
    corners = {_key(p) for outline in outlines.values() for p in outline}
    directed: dict[tuple, str] = {}
    for space, outline in outlines.items():
        ring = [_key(p) for p in _ccw(list(outline))]
        for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
            cuts = sorted(
                (c for c in corners if _on_segment(c, a, b)),
                key=lambda c: (c[0] - a[0]) ** 2 + (c[1] - a[1]) ** 2,
            )
            points = [a, *cuts, b]
            for p, q in pairwise(points):
                directed[(p, q)] = space
    shared = []
    outline_edges = {}
    for (p, q), space in directed.items():
        if (q, p) in directed:
            if p < q:
                shared.append((p, q, space, directed[(q, p)]))
        else:
            outline_edges[p] = (q, space)
    if not outline_edges:
        raise TerminalError(["the spaces have no outline"])
    start = min(outline_edges)
    ring, owners, point = [], [], start
    while True:
        ring.append(point)
        point, space = outline_edges.pop(point)
        owners.append(space)
        if point == start:
            break
    if outline_edges:
        raise TerminalError(
            [
                "the spaces don't join into one outline (separate groups, or a "
                "courtyard enclosed by spaces): the whole-terminal case needs one"
            ]
        )
    return ring, shared, owners


def _external_walls(
    terminal: ResolvedTerminal,
    footprint: list[Point],
    owners: list[str],
    height: float,
    tops: dict[str, float],
) -> list[ExternalWall]:
    """Return each outline edge's external wall, from its space's own."""
    origins = {s.id: s.origin for s in terminal.terminal.spaces}
    walls = []
    count = len(footprint)
    for edge in range(count):
        a, b = footprint[edge], footprint[(edge + 1) % count]
        space = owners[edge]
        room = terminal.rooms[space]
        h = tops[space] - origins[space][2]
        ox, oy = origins[space][0], origins[space][1]
        for wall in room.external_walls:
            p = room.footprint[wall.edge]
            q = room.footprint[(wall.edge + 1) % len(room.footprint)]
            p, q = (p[0] + ox, p[1] + oy), (q[0] + ox, q[1] + oy)
            if not (_within(a, p, q) and _within(b, p, q)):
                continue
            length = math.dist(a, b)
            share = length / math.dist(p, q)
            glass = wall.window_fraction * h / height
            # Keep the glazing's and the opaque wall's areas at the space's height.
            opaque = (
                h * (1 - wall.window_fraction) / (height - h * wall.window_fraction)
            )
            walls.append(
                ExternalWall(
                    edge=edge,
                    u_value=wall.u_value * opaque if opaque > 0 else wall.u_value,
                    window_fraction=glass,
                    window_u_value=wall.window_u_value,
                    solar_w=wall.solar_w * share,
                    sill_m=wall.sill_m,
                    sun_altitude_deg=wall.sun_altitude_deg,
                )
            )
            break
    return walls


def _within(point, a, b) -> bool:
    return _key(point) in (_key(a), _key(b)) or _on_segment(point, a, b)


def _outdoor_openings(terminal: ResolvedTerminal) -> list[Opening]:
    origins = {s.id: s.origin for s in terminal.terminal.spaces}
    openings = []
    for link in terminal.links:
        if link.b is not None or link.open_fraction <= 0:
            continue
        opening = link.a.opening
        if opening.state != "open":
            continue
        o = origins[link.a.space]
        size = tuple(
            v * link.open_fraction if i < 2 else v for i, v in enumerate(opening.size)
        )
        openings.append(
            opening.model_copy(
                update={
                    "name": f"{link.a.space}: {opening.name}",
                    "centre": (
                        opening.centre[0] + o[0],
                        opening.centre[1] + o[1],
                        opening.centre[2] + o[2],
                    ),
                    "size": size,
                    "connects_to": "outdoors",
                    "outside_c": None,
                    "outside_co2_ppm": None,
                    "outside_pressure_pa": 0.0,
                }
            )
        )
    return openings


def _partitions(
    terminal: ResolvedTerminal, shared: list[tuple[Point, Point, str, str]]
) -> list[Partition]:
    """Return a partition on each shared wall, gapped at its open paired openings."""
    gaps_by_pair = _gaps_by_pair(terminal)
    partitions = []
    for index, (p, q, a, b) in enumerate(_merge_shared(shared)):
        gaps = [
            Gap(centre=centre, size=size)
            for centre, size in gaps_by_pair[frozenset((a, b))]
            if _within((centre[0], centre[1]), p, q)
        ]
        partitions.append(
            Partition(name=f"{a} | {b} ({index})", start=p, end=q, gaps=gaps)
        )
    return partitions


def _merge_shared(shared):
    """Join collinear touching shared segments between the same two spaces."""
    merged: list[list] = []
    for p, q, a, b in sorted(shared, key=lambda s: (s[0], s[1])):
        if merged:
            last = merged[-1]
            same = {last[2], last[3]} == {a, b}
            collinear = (
                abs(last[0][0] - last[1][0]) < 1e-9 and abs(p[0] - q[0]) < 1e-9
            ) or (abs(last[0][1] - last[1][1]) < 1e-9 and abs(p[1] - q[1]) < 1e-9)
            if same and collinear and last[1] == p:
                last[1] = q
                continue
        merged.append([p, q, a, b])
    return [tuple(m) for m in merged]


def stacked_outline(cells: PlanCells) -> tuple[list[Point], list[tuple[str, ...]]]:
    """Return the covered cells' outline and the spaces over each of its edges.

    Raises:
        TerminalError: The cells form more than one outline, a hole, or touch
            only at a corner.
    """
    xs, ys = cells.xs.tolist(), cells.ys.tolist()
    cov = cells.covered()
    nx, ny = cov.shape
    starts: dict[Point, tuple[Point, tuple[str, ...]]] = {}

    def add(p: Point, q: Point, owners: tuple[str, ...]) -> None:
        if p in starts:
            raise TerminalError(
                [
                    "the spaces touch only at a corner: the whole-terminal case needs "
                    "them joined along walls"
                ]
            )
        starts[p] = (q, owners)

    for i in range(nx):
        for j in range(ny):
            if not cov[i, j]:
                continue
            owners = tuple(sorted(s.id for s in cells.spaces(i, j)))
            x0, x1, y0, y1 = xs[i], xs[i + 1], ys[j], ys[j + 1]
            if j == 0 or not cov[i, j - 1]:
                add((x0, y0), (x1, y0), owners)
            if i == nx - 1 or not cov[i + 1, j]:
                add((x1, y0), (x1, y1), owners)
            if j == ny - 1 or not cov[i, j + 1]:
                add((x1, y1), (x0, y1), owners)
            if i == 0 or not cov[i - 1, j]:
                add((x0, y1), (x0, y0), owners)
    start = min(starts)
    points, owner_list, point = [], [], start
    while True:
        points.append(point)
        point, owners = starts.pop(point)
        owner_list.append(owners)
        if point == start:
            break
    if starts:
        raise TerminalError(
            [
                "the spaces don't join into one outline (separate groups, or a "
                "courtyard enclosed by spaces): the whole-terminal case needs one"
            ]
        )
    # Join straight runs with the same spaces over them.
    count = len(points)
    keep = []
    for k in range(count):
        prev, here, nxt = points[k - 1], points[k], points[(k + 1) % count]
        straight = (prev[0] == here[0] == nxt[0]) or (prev[1] == here[1] == nxt[1])
        if not (straight and owner_list[k - 1] == owner_list[k]):
            keep.append(k)
    ring = [points[k] for k in keep]
    owners_out = [owner_list[k] for k in keep]
    return ring, owners_out


def stacked_solids(cells: PlanCells, height: float) -> list[Obstacle]:
    """Return the solid over the covered cells where no space stands.

    The floors between storeys, the volume over a low space and under a raised
    one, as few boxes as rows of equal cells allow. A solid with a space on it
    is a floor (walkable).
    """
    cov = cells.covered()
    nx, ny = cov.shape
    gaps: dict[tuple[int, int], tuple] = {}
    for i in range(nx):
        for j in range(ny):
            if not cov[i, j]:
                continue
            solid, z = [], 0.0
            for space in cells.spaces(i, j):
                if space.z0 > z + 1e-6:
                    solid.append((round(z, 6), round(space.z0, 6)))
                z = max(z, space.top)
            if z < height - 1e-6:
                solid.append((round(z, 6), round(height, 6)))
            if solid:
                gaps[i, j] = tuple(solid)
    runs: list[list] = []
    for j in range(ny):
        i = 0
        while i < nx:
            if (i, j) not in gaps:
                i += 1
                continue
            end = i
            while end + 1 < nx and gaps.get((end + 1, j)) == gaps[i, j]:
                end += 1
            runs.append([i, end, j, j, gaps[i, j]])
            i = end + 1
    merged: list[list] = []
    for run in runs:
        for box in merged:
            if box[:2] == run[:2] and box[4] == run[4] and box[3] == run[2] - 1:
                box[3] = run[3]
                break
        else:
            merged.append(run)
    xs, ys = cells.xs.tolist(), cells.ys.tolist()
    solids = []
    for n, (i0, i1, j0, j1, intervals) in enumerate(merged):
        x0, x1, y0, y1 = xs[i0], xs[i1 + 1], ys[j0], ys[j1 + 1]
        for low, high in intervals:
            solids.append(
                Obstacle(
                    name=f"solid {n} ({low:g}-{high:g} m)",
                    polygon=[(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
                    z_m=(low, high),
                    walkable=high < height - 1e-6,
                )
            )
    return solids


def _gaps_by_pair(terminal: ResolvedTerminal) -> dict[frozenset, list[tuple]]:
    """Return each open paired opening's centre and size, by its two spaces."""
    origins = {s.id: s.origin for s in terminal.terminal.spaces}
    gaps_by_pair: dict[frozenset, list[tuple]] = defaultdict(list)
    for link in terminal.links:
        if link.b is None or link.open_fraction <= 0:
            continue
        opening = link.a.opening
        o = origins[link.a.space]
        centre = (
            opening.centre[0] + o[0],
            opening.centre[1] + o[1],
            opening.centre[2] + o[2],
        )
        size = tuple(
            v * link.open_fraction if i < 2 else v for i, v in enumerate(opening.size)
        )
        gaps_by_pair[frozenset((link.a.space, link.b.space))].append((centre, size))
    return gaps_by_pair


def _stacked_partitions(
    terminal: ResolvedTerminal, cells: PlanCells
) -> list[Partition]:
    """Return a partition on each wall between two spaces, over both their heights."""
    cov = cells.covered()
    nx, ny = cov.shape
    xs, ys = cells.xs.tolist(), cells.ys.tolist()
    runs: dict[tuple, list[tuple[float, float]]] = defaultdict(list)
    for i in range(nx):
        for j in range(ny):
            if not cov[i, j]:
                continue
            here = cells.spaces(i, j)
            for di, dj in ((1, 0), (0, 1)):
                ni, nj = i + di, j + dj
                if ni >= nx or nj >= ny or not cov[ni, nj]:
                    continue
                there = cells.spaces(ni, nj)
                ids_here = {s.id for s in here}
                ids_there = {s.id for s in there}
                for a in here:
                    for b in there:
                        if a.id in ids_there or b.id in ids_here:
                            continue
                        low, high = max(a.z0, b.z0), min(a.top, b.top)
                        if high - low <= 1e-6:
                            continue
                        if di:  # wall at x = xs[ni], along y
                            key = ("y", xs[ni], *sorted((a.id, b.id)), low, high)
                            runs[key].append((ys[j], ys[j + 1]))
                        else:  # wall at y = ys[nj], along x
                            key = ("x", ys[nj], *sorted((a.id, b.id)), low, high)
                            runs[key].append((xs[i], xs[i + 1]))
    gaps_by_pair = _gaps_by_pair(terminal)
    partitions = []
    for (along, at, a, b, low, high), spans in sorted(runs.items()):
        spans.sort()
        joined = [list(spans[0])]
        for start, end in spans[1:]:
            if abs(start - joined[-1][1]) < 1e-9:
                joined[-1][1] = end
            else:
                joined.append([start, end])
        for start, end in joined:
            if along == "x":
                p, q = (start, at), (end, at)
            else:
                p, q = (at, start), (at, end)
            gaps = [
                Gap(centre=centre, size=size)
                for centre, size in gaps_by_pair[frozenset((a, b))]
                if _within((centre[0], centre[1]), p, q)
                and low - 1e-6 <= centre[2] <= high + 1e-6
            ]
            partitions.append(
                Partition(
                    name=f"{a} | {b} ({len(partitions)})",
                    start=p,
                    end=q,
                    z_m=(low, high),
                    gaps=gaps,
                )
            )
    return partitions


def _stacked_external_walls(
    terminal: ResolvedTerminal,
    footprint: list[Point],
    owners: list[tuple[str, ...]],
    height: float,
) -> list[ExternalWall]:
    """Return each outline edge's external wall from every space over it, by area.

    The merged wall is as tall as the terminal: its glazing is the spaces'
    glazing areas, and its U-value gives their opaque walls' conductance.
    """
    origins = {s.id: s.origin for s in terminal.terminal.spaces}
    walls = []
    count = len(footprint)
    for edge in range(count):
        a, b = footprint[edge], footprint[(edge + 1) % count]
        found = []
        for space in owners[edge]:
            room = terminal.rooms[space]
            ox, oy, oz = origins[space]
            for wall in room.external_walls:
                p = room.footprint[wall.edge]
                q = room.footprint[(wall.edge + 1) % len(room.footprint)]
                p, q = (p[0] + ox, p[1] + oy), (q[0] + ox, q[1] + oy)
                if _within(a, p, q) and _within(b, p, q):
                    share = math.dist(a, b) / math.dist(p, q)
                    found.append((room.height_m, oz, wall, share))
                    break
        if not found:
            continue
        glass_h = sum(h * w.window_fraction for h, _, w, _ in found)
        opaque_ua = sum(h * (1 - w.window_fraction) * w.u_value for h, _, w, _ in found)
        opaque_h = height - glass_h
        first = found[0][2]
        lowest = min(found, key=lambda f: f[1])
        walls.append(
            ExternalWall(
                edge=edge,
                u_value=opaque_ua / opaque_h if opaque_ua > 0 else first.u_value,
                window_fraction=glass_h / height,
                window_u_value=(
                    sum(
                        h * w.window_fraction * w.window_u_value
                        for h, _z, w, _s in found
                    )
                    / glass_h
                    if glass_h > 0
                    else first.window_u_value
                ),
                solar_w=sum(w.solar_w * share for _, _, w, share in found),
                sill_m=lowest[1] + lowest[2].sill_m,
                sun_altitude_deg=first.sun_altitude_deg,
            )
        )
    return walls


def air_cells(room: Room, grid) -> int:
    """Return about how many cells of a merged room's grid are air.

    Each plan column inside a space, times the grid's layers within that space's
    height: cheap on a grid of tens of millions (furniture is left in).
    """
    import numpy as np

    from simulation.case.mesh_grid import inside_polygon

    xs, ys, zs = (grid.lines(a) for a in range(3))
    cx, cy = (xs[1:] + xs[:-1]) / 2, (ys[1:] + ys[:-1]) / 2
    cz = (zs[1:] + zs[:-1]) / 2
    gx, gy = np.meshgrid(cx, cy, indexing="ij")
    columns = np.column_stack([gx.ravel(), gy.ravel(), np.zeros(gx.size)])
    total = 0
    for region in room.regions:
        inside = int(inside_polygon(columns, region.polygon).sum())
        low, high = region.z_m or (0.0, room.height_m)
        total += inside * int(((cz > low) & (cz < high)).sum())
    return total


def main(argv: list[str] | None = None) -> int:
    """Plan, write or check the whole-terminal case."""
    import argparse
    import json
    from pathlib import Path

    from simulation.case.mesh_grid import grid_for_room
    from simulation.cluster import plan_cluster
    from simulation.rooms import room_yaml
    from simulation.terminal import load_terminal

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("plan", "Cells, nodes, hours and cost on the cluster"),
        ("write", "Write the merged room file, to run with `simulate`"),
        ("compare", "Each space in a finished run against the network"),
        ("request", "Create the run folder for the whole terminal (a cluster job)"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("terminal", type=Path)
        command.add_argument("--scenario")
        if name == "plan":
            command.add_argument("--mesh", default="facility")
            command.add_argument("--price-per-node-hour", type=float)
            command.add_argument("--json", action="store_true")
        if name == "write":
            command.add_argument("--out", type=Path, required=True)
        if name == "compare":
            command.add_argument("run_dir", type=Path)
        if name == "request":
            command.add_argument("--mesh", default="facility")
            command.add_argument("--runs", type=Path, help="Runs folder")
    args = parser.parse_args(argv)
    terminal = load_terminal(args.terminal, args.scenario)
    room = terminal_room(terminal)
    if args.command == "write":
        args.out.write_text(room_yaml(room))
        print(f"Wrote {args.out}: {len(terminal.rooms)} spaces in one room")
        return 0
    if args.command == "request":
        from simulation.runs import RunRequest, create_run

        request = RunRequest(
            room=room, scenario=room.default_scenario(), mesh=args.mesh
        )
        print(create_run(request, runs_dir=args.runs).id)
        return 0
    if args.command == "plan":
        grid = grid_for_room(room, args.mesh)
        cells = air_cells(room, grid)
        plan = plan_cluster(
            cells, grid.cell_count, price_per_node_hour=args.price_per_node_hour
        )
        if args.json:
            print(json.dumps({"grid_cells": grid.cell_count, **plan.as_dict()}))
        else:
            print(f"{grid.cell_count:,} grid cells, {cells:,} of them air.")
            print(plan.describe())
        return 0
    print(
        compare_table(terminal, json.loads((args.run_dir / "summary.json").read_text()))
    )
    return 0


def compare_table(terminal: ResolvedTerminal, summary: dict) -> str:
    """Return each space's CFD occupied air against the network's."""
    from simulation.terminal_network import solve_network

    network = solve_network(terminal)
    regions = summary.get("regions") or {}
    lines = [f"{'space':16} {'network':>8} {'CFD':>8} {'diff':>6}"]
    for space in network.spaces:
        cfd = regions.get(space.id, {}).get("air_c")
        if cfd is None:
            lines.append(f"{space.id:16} {space.room_c:8.2f} {'-':>8}")
            continue
        lines.append(
            f"{space.id:16} {space.room_c:8.2f} {cfd:8.2f} {cfd - space.room_c:+6.2f}"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
