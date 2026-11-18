"""Describe the structured background grid and pick its cells by shape.

`blockMesh` builds one hex block over the room's bounding box. Its cells are
numbered with x fastest, then y, then z, so a cell's label is
`i + nx * (j + ny * k)`, and every selection below is a label array in that order.

The grid is graded: along each axis its lines fall on every device, obstacle
and wall edge, cells are small where the presets ask (diffusers, fans, the
occupied zone) and grow by at most 1.2 per cell elsewhere. `blockMesh` makes
a uniform grid with the same cell counts, and the case writer then moves its
points onto these lines (blockMesh numbers points `i + (nx+1)(j + (ny+1)k)`), so
the topology, and every label below, is unchanged.
"""

import itertools
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from simulation.openings import opening_geometry
from simulation.room import Room, Vec3

MeshPreset = Literal["coarse", "medium", "fine", "facility"]

# Kept for the first plan's uniform presets and older runs.
CELL_SIZE_M: dict[str, float] = {"coarse": 0.25, "medium": 0.15, "fine": 0.1}


@dataclass(frozen=True)
class RegionTargets:
    """Target cell sizes: near devices and bodies, in the occupied zone, elsewhere."""

    devices: float
    occupied: float
    elsewhere: float


# Diffusers need 4 to 6 cells across [SrebricChen02]; the ceiling jet needs
# 5 to 10 cm cells next to the ceiling. On a structured grid a refined band runs
# across the whole room, so part 02's targets give about 5 times its cell
# estimates; coarse is kept a quick look (4 cells across a 600 mm diffuser),
# medium and fine take part 02's coarse and medium (see progress.md).
PRESET_TARGETS: dict[str, RegionTargets] = {
    "coarse": RegionTargets(0.15, 0.25, 0.35),
    "medium": RegionTargets(0.10, 0.20, 0.30),
    "fine": RegionTargets(0.06, 0.12, 0.20),
    # Halls and terminals (part 07): coarse in the roof space, 50 cm where people
    # are. Devices get 25 cm, not part 02's 10 cm: rows of nozzles at many
    # positions would refine bands across the whole hall (progress.md).
    "facility": RegionTargets(0.25, 0.50, 2.0),
}
FACILITY_CELL_BUDGET = 3_000_000
"""Published terminal studies used about 3 M cells [Liu09]."""
OCCUPIED_TOP_M = 2.0
GROWTH = 1.2
DEVICE_MARGIN_CELLS = 2


@dataclass(frozen=True)
class MeshGrid:
    """A structured grid of hex cells: the line positions along each axis."""

    x: tuple[float, ...]
    y: tuple[float, ...]
    z: tuple[float, ...]

    @classmethod
    def uniform(
        cls, origin: Vec3, counts: tuple[int, int, int], spacing: Vec3
    ) -> MeshGrid:
        """Return a grid of equal cells: the first plan's grid."""
        lines = [
            tuple(float(v) for v in o + d * np.arange(n + 1))
            for o, n, d in zip(origin, counts, spacing, strict=True)
        ]
        return cls(*lines)  # type: ignore[arg-type]

    def lines(self, axis: int) -> NDArray[np.float64]:
        """Return the line positions along an axis."""
        return np.asarray((self.x, self.y, self.z)[axis], dtype=float)

    def sizes(self, axis: int) -> NDArray[np.float64]:
        """Return the cell sizes along an axis."""
        return np.diff(self.lines(axis))

    @property
    def origin(self) -> Vec3:
        """Return the grid's lowest corner."""
        return (self.x[0], self.y[0], self.z[0])

    @property
    def counts(self) -> tuple[int, int, int]:
        """Return the number of cells along each axis."""
        return (len(self.x) - 1, len(self.y) - 1, len(self.z) - 1)

    @property
    def spacing(self) -> Vec3:
        """Return the largest cell size along each axis."""
        return tuple(float(self.sizes(a).max()) for a in range(3))  # type: ignore[return-value]

    @property
    def is_uniform(self) -> bool:
        """Return whether every cell along each axis is the same size."""
        return all(np.ptp(self.sizes(a)) < 1e-9 for a in range(3))

    @property
    def cell_count(self) -> int:
        """Return the number of cells before trimming to the room."""
        nx, ny, nz = self.counts
        return nx * ny * nz

    @property
    def cell_volume_m3(self) -> float:
        """Return the mean cell volume."""
        (x0, y0, z0), (x1, y1, z1) = self.origin, self.corner()
        return (x1 - x0) * (y1 - y0) * (z1 - z0) / self.cell_count

    def corner(self) -> Vec3:
        """Return the corner opposite the origin."""
        return (self.x[-1], self.y[-1], self.z[-1])

    def centres(self) -> NDArray[np.float64]:
        """Return every cell centre as an (n, 3) array, in label order."""
        axes = [(line[1:] + line[:-1]) / 2 for line in map(self.lines, range(3))]
        z, y, x = np.meshgrid(axes[2], axes[1], axes[0], indexing="ij")
        return np.column_stack([x.ravel(), y.ravel(), z.ravel()])

    def volumes(self) -> NDArray[np.float64]:
        """Return every cell's volume, in label order."""
        dz, dy, dx = np.meshgrid(
            self.sizes(2), self.sizes(1), self.sizes(0), indexing="ij"
        )
        return (dx * dy * dz).ravel()

    def indices(self, points: NDArray[np.float64]) -> NDArray[np.int64]:
        """Return the (i, j, k) grid index of each point as an (n, 3) array."""
        columns = []
        for axis in range(3):
            line = self.lines(axis)
            index = np.searchsorted(line, points[:, axis], side="right") - 1
            columns.append(np.clip(index, 0, len(line) - 2))
        return np.column_stack(columns).astype(np.int64)

    def local_size(self, axis: int, coordinate: float) -> float:
        """Return the size of the cell at a coordinate along an axis."""
        line = self.lines(axis)
        index = int(
            np.clip(
                np.searchsorted(line, coordinate, side="right") - 1, 0, len(line) - 2
            )
        )
        return float(line[index + 1] - line[index])

    def label_sizes(self, labels: NDArray[np.int64]) -> NDArray[np.float64]:
        """Return the (dx, dy, dz) of the given cells as an (n, 3) array."""
        nx, ny, _ = self.counts
        i = labels % nx
        j = (labels // nx) % ny
        k = labels // (nx * ny)
        return np.column_stack([self.sizes(0)[i], self.sizes(1)[j], self.sizes(2)[k]])


def grid_payload(grid: MeshGrid) -> dict:
    """Return the grid for the viewer: line positions, and the older uniform fields.

    `spacing` is the largest cell per axis; readers of runs before graded grids
    (format 4) have only `origin`, `spacing` and `counts`.
    """
    return {
        "origin": [round(v, 6) for v in grid.origin],
        "spacing": [round(v, 6) for v in grid.spacing],
        "counts": list(grid.counts),
        "x": [round(v, 5) for v in grid.x],
        "y": [round(v, 5) for v in grid.y],
        "z": [round(v, 5) for v in grid.z],
    }


def grid_for_room(room: Room, preset: MeshPreset) -> MeshGrid:
    """Return the graded grid over the room's bounding box for a preset.

    Cached by the room's content: the page asks for every preset of every room,
    and a hall's grid takes about 0.1 s to build.
    """
    return _grid_for(room.model_dump_json(), preset)


@lru_cache(maxsize=128)
def _grid_for(room_json: str, preset: MeshPreset) -> MeshGrid:
    room = Room.model_validate_json(room_json)
    targets = PRESET_TARGETS[preset]
    xs = [p[0] for p in room.footprint]
    ys = [p[1] for p in room.footprint]
    # O2 openings mesh a buffer of outside air beyond the wall (part 05).
    for shape in opening_geometry(room):
        if shape.buffer_low and shape.buffer_high:
            xs += [shape.buffer_low[0], shape.buffer_high[0]]
            ys += [shape.buffer_low[1], shape.buffer_high[1]]
    bounds = ((min(xs), max(xs)), (min(ys), max(ys)), (0.0, room.height_m))
    lines = [_axis_lines(room, axis, bounds[axis], targets) for axis in range(3)]
    return MeshGrid(*lines)  # type: ignore[arg-type]


def _axis_lines(
    room: Room, axis: int, bounds: tuple[float, float], targets: RegionTargets
) -> tuple[float, ...]:
    """Return one axis's lines: on the room's bounds and walls, sized by the targets.

    The target size along the axis (device spans, occupied zone, elsewhere) is
    limited to grow by 1.2 per cell, then lines are placed between key lines so
    each cell is as big as the target where it sits (equidistribution of
    1 / size), which lands exactly on every key line.
    """
    low, high = bounds
    samples = np.linspace(low, high, max(200, int((high - low) / 0.002) + 1))
    raw = _raw_targets(room, axis, samples, targets)
    size = _growth_limited(samples, raw)
    keys = _key_lines(room, axis, bounds, samples, size)
    density = np.concatenate(
        [[0.0], np.cumsum(np.diff(samples) * 2 / (size[1:] + size[:-1]))]
    )
    lines = [low]
    for start, end in itertools.pairwise(keys):
        a, b = np.interp([start, end], samples, density)
        count = max(1, round(b - a))
        targets_along = a + (b - a) * np.arange(1, count) / count
        lines.extend(float(v) for v in np.interp(targets_along, density, samples))
        lines.append(end)
    return tuple(lines)


def _raw_targets(
    room: Room, axis: int, samples: NDArray[np.float64], targets: RegionTargets
) -> NDArray[np.float64]:
    """Return the preset's target size at each sample along an axis."""
    if axis == 2:
        # The occupied zone above every floor: the ground, levels, raked tiers.
        occupied = samples <= OCCUPIED_TOP_M
        for z, _, _ in room.floors():
            occupied |= (samples >= z) & (samples <= z + OCCUPIED_TOP_M)
        raw = np.where(occupied, targets.occupied, targets.elsewhere)
    else:
        raw = np.full(len(samples), targets.occupied)
    margin = DEVICE_MARGIN_CELLS * targets.devices
    for item in [*room.supplies, *room.returns]:
        low, high = item.bounds()[0][axis], item.bounds()[1][axis]
        raw[(samples >= low - margin) & (samples <= high + margin)] = targets.devices
    for fan in room.fans:
        reach = fan.diameter_m / 2 + margin
        near = np.abs(samples - fan.centre[axis]) <= reach
        raw[near] = targets.devices
    return raw


def _growth_limited(
    samples: NDArray[np.float64], raw: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Return sizes that grow by at most 1.2 per cell: size <= t(y) + 0.2 |x - y|."""
    size = raw.copy()
    rate = GROWTH - 1
    for k in range(1, len(size)):
        size[k] = min(size[k], size[k - 1] + rate * (samples[k] - samples[k - 1]))
    for k in range(len(size) - 2, -1, -1):
        size[k] = min(size[k], size[k + 1] + rate * (samples[k + 1] - samples[k]))
    return size


def _key_lines(
    room: Room,
    axis: int,
    bounds: tuple[float, float],
    samples: NDArray[np.float64],
    size: NDArray[np.float64],
) -> list[float]:
    """Return the lines the grid must hit: bounds, wall corners, openings' edges.

    A corner closer than half a cell to the last key is dropped (the wall then
    falls within half a cell of a line, as on a uniform grid).
    """
    low, high = bounds
    keys = {low, high}
    if axis < 2:
        keys.update(p[axis] for p in room.footprint)
    else:
        # A slab's faces, so a thin slab is at least one cell thick.
        for level in room.levels:
            keys.update((level.z_m - level.thickness_m, level.z_m))
    for cut in room.body:
        # A car's dashboard and firewall faces lie on grid lines (part 15).
        plane_axes = (0, 2) if cut.plane == "xz" else (1, 2)
        if axis in plane_axes:
            keys.update(p[plane_axes.index(axis)] for p in cut.polygon)
    if room.section is not None and axis > 0:
        # The cabin lining's corners, so its faces lie on grid lines (part 14).
        keys.update(p[axis - 1] for p in room.section)
    for partition in room.partitions:
        if axis < 2:
            keys.update((partition.start[axis], partition.end[axis]))
        elif partition.z_m is not None:
            keys.update(partition.z_m)
        for gap in partition.gaps:
            keys.update(
                (
                    gap.centre[axis] - gap.size[axis] / 2,
                    gap.centre[axis] + gap.size[axis] / 2,
                )
            )
    for shape in opening_geometry(room):
        keys.update((shape.low[axis], shape.high[axis]))
        if shape.buffer_low and shape.buffer_high:
            keys.update((shape.buffer_low[axis], shape.buffer_high[axis]))
    kept = [low]
    for key in sorted(k for k in keys if low < k < high):
        local = float(np.interp(key, samples, size))
        if key - kept[-1] >= 0.5 * local and high - key >= 0.5 * local:
            kept.append(key)
    kept.append(high)
    return kept


def inside_polygon(
    points: NDArray[np.float64], polygon: list[tuple[float, float]]
) -> NDArray[np.bool_]:
    """Return which points lie inside a polygon in plan, by ray casting."""
    x, y = points[:, 0], points[:, 1]
    inside = np.zeros(len(points), dtype=bool)
    count = len(polygon)
    for i in range(count):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % count]
        if y1 == y2:
            continue
        spans = (y1 > y) != (y2 > y)
        crossing = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
        inside ^= spans & (x < crossing)
    return inside


def inside_box(points: NDArray[np.float64], low: Vec3, high: Vec3) -> NDArray[np.bool_]:
    """Return which points lie inside an axis-aligned box."""
    return np.all((points >= np.asarray(low)) & (points <= np.asarray(high)), axis=1)


def inside_disc(
    points: NDArray[np.float64],
    centre: Vec3,
    axis: Vec3,
    radius: float,
    thickness: float,
) -> NDArray[np.bool_]:
    """Return which points lie inside a disc: a short cylinder around `axis`."""
    offset = points - np.asarray(centre)
    direction = np.asarray(axis) / np.linalg.norm(axis)
    along = offset @ direction
    across = np.linalg.norm(offset - np.outer(along, direction), axis=1)
    return (np.abs(along) <= thickness / 2) & (across <= radius)


def near_segment(
    points: NDArray[np.float64],
    start: tuple[float, float],
    end: tuple[float, float],
    distance: float,
) -> NDArray[np.bool_]:
    """Return which points lie within `distance` of a segment, in plan."""
    a = np.asarray(start)
    b = np.asarray(end)
    ab = b - a
    plan = points[:, :2]
    share = np.clip(((plan - a) @ ab) / float(ab @ ab), 0.0, 1.0)
    nearest = a + np.outer(share, ab)
    return np.linalg.norm(plan - nearest, axis=1) <= distance
