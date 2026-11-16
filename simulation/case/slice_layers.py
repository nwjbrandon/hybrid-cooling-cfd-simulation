"""Pick the grid layers the viewer shows: horizontal slices and one section."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from simulation.case.mesh_grid import MeshGrid
from simulation.constants import SLICE_HEIGHTS_M
from simulation.room import Room

PLAN_AXIS = 2
SECTION_AXIS = 1
SECTION = "section"


@dataclass(frozen=True)
class SliceLayer:
    """One layer of grid cells, flattened row by row for the viewer.

    A plan slice is a z layer, flattened as `j * nx + i`; the section is a y row,
    flattened as `k * nx + i`.
    """

    key: str
    axis: int
    layer: int
    position: float
    nx: int
    rows: int

    @property
    def size(self) -> int:
        """Return the number of grid positions in the layer."""
        return self.nx * self.rows

    def pick(
        self, index: NDArray[np.int64]
    ) -> tuple[NDArray[np.bool_], NDArray[np.int64]]:
        """Return which cells lie in the layer, and their flat positions in it."""
        mask = index[:, self.axis] == self.layer
        picked = index[mask]
        row = picked[:, 2] if self.axis == SECTION_AXIS else picked[:, 1]
        return mask, row * self.nx + picked[:, 0]


def slice_layers(grid: MeshGrid, room: Room) -> list[SliceLayer]:
    """Return a layer per slice height below the ceiling, then the section.

    The section is the row of cells through the first supply diffuser.
    """
    nx, ny, nz = grid.counts
    layers = [
        SliceLayer(
            key=f"{height:g}",
            axis=PLAN_AXIS,
            layer=_cell_at(grid, 2, height),
            position=height,
            nx=nx,
            rows=ny,
        )
        for height in SLICE_HEIGHTS_M
        if height < room.height_m
    ]
    section_y = room.supplies[0].centre[1]
    row = _cell_at(grid, 1, section_y)
    y = grid.lines(1)
    layers.append(
        SliceLayer(
            key=SECTION,
            axis=SECTION_AXIS,
            layer=row,
            position=float((y[row] + y[row + 1]) / 2),
            nx=nx,
            rows=nz,
        )
    )
    return layers


def _cell_at(grid: MeshGrid, axis: int, coordinate: float) -> int:
    """Return the index of the cell containing a coordinate along an axis."""
    line = grid.lines(axis)
    index = int(np.searchsorted(line, coordinate, side="right")) - 1
    return min(max(index, 0), len(line) - 2)


def to_grid(
    flat: NDArray[np.int64], values: NDArray[np.float64], size: int, digits: int = 3
) -> list[float | None]:
    """Return a layer's values in viewer order, None where there is no air."""
    grid: list[float | None] = [None] * size
    for cell, value in zip(flat.tolist(), values.tolist(), strict=True):
        grid[cell] = round(value, digits) if np.isfinite(value) else None
    return grid


def layer_cells(
    grid: MeshGrid, room: Room, fluid: NDArray[np.int64]
) -> NDArray[np.int64]:
    """Return the air cells in any layer, in label order: where the probes sit."""
    index = grid.indices(grid.centres()[fluid])
    keep = np.zeros(len(fluid), dtype=bool)
    for layer in slice_layers(grid, room):
        keep |= layer.pick(index)[0]
    return fluid[keep]
