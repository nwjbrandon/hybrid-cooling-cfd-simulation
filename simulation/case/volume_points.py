"""Choose the air cells recorded for the 3D replay.

Every air cell is recorded while the room has at most `full_limit` of them
(250,000 by default, `SIMULATION_VOLUME_FULL_LIMIT` in `.env`). Above that, every
n-th cell along each axis, with n the smallest that fits: the sampled grid's
cells are blocks of n by n by n cells, each holding the value of its first cell.
"""

import os
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from simulation.case.mesh_grid import MeshGrid

FULL_LIMIT = int(os.environ.get("SIMULATION_VOLUME_FULL_LIMIT", "250000"))


@dataclass(frozen=True)
class VolumeSampling:
    """Which air cells are recorded, and where each goes in the dense volume."""

    stride: int
    labels: NDArray[np.int64]
    dense_index: NDArray[np.int64]
    x: NDArray[np.float64]
    y: NDArray[np.float64]
    z: NDArray[np.float64]

    @property
    def shape(self) -> tuple[int, int, int]:
        """Return the sampled grid's cell counts."""
        return (len(self.x) - 1, len(self.y) - 1, len(self.z) - 1)

    def dense(self, values: NDArray[np.float64]) -> NDArray[np.float64]:
        """Place values (in `labels` order) in the dense array, NaN elsewhere."""
        nx, ny, nz = self.shape
        trailing = values.shape[1:]
        out = np.full((nx * ny * nz, *trailing), np.nan)
        out[self.dense_index] = values
        return out


def volume_sampling(
    grid: MeshGrid, fluid: NDArray[np.int64], full_limit: int = FULL_LIMIT
) -> VolumeSampling:
    """Return the cells to record: all air, or every n-th cell per axis if too many."""
    nx, ny, _ = grid.counts
    stride = 1
    while _sampled_count(fluid, nx, ny, stride) > full_limit:
        stride += 1
    i = fluid % nx
    j = (fluid // nx) % ny
    k = fluid // (nx * ny)
    keep = (i % stride == 0) & (j % stride == 0) & (k % stride == 0)
    labels = fluid[keep]
    lines = [_sampled_lines(grid.lines(a), stride) for a in range(3)]
    sx, sy = len(lines[0]) - 1, len(lines[1]) - 1
    dense_index = (i[keep] // stride) + sx * (
        (j[keep] // stride) + sy * (k[keep] // stride)
    )
    return VolumeSampling(stride, labels, dense_index, *lines)


def _sampled_count(fluid: NDArray[np.int64], nx: int, ny: int, stride: int) -> int:
    if stride == 1:
        return len(fluid)
    i = fluid % nx
    j = (fluid // nx) % ny
    k = fluid // (nx * ny)
    return int(((i % stride == 0) & (j % stride == 0) & (k % stride == 0)).sum())


def _sampled_lines(lines: NDArray[np.float64], stride: int) -> NDArray[np.float64]:
    sampled = lines[::stride]
    if sampled[-1] != lines[-1]:
        sampled = np.append(sampled, lines[-1])
    return sampled
