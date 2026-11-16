"""The ASHRAE 55 cooling effect of moving air, per cell, fast.

`pythermalcomfort.cooling_effect` solves SET by root finding, about 1 s per
20,000 cells. Humidity, activity and clothing are fixed for a run, so for many
cells it is tabulated once over air temperature, radiant temperature and
relative speed, and interpolated (linear; within 0.02 K of the direct value
above 0.15 m/s, see the tests).

Just above 0.1 m/s the root finder often fails and returns 0 (13 % of cells
between 0.10 and 0.14 m/s in a sample office range). The cooling effect is 0 at
0.1 m/s by definition, so a failed value is filled in along the speed axis,
linearly from 0 at 0.1 m/s to the first value that solved. Cells filled in this
way are counted, so a run can report them.
"""

import warnings
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from pythermalcomfort.models import cooling_effect as ce_direct
from scipy.interpolate import RegularGridInterpolator

from simulation.constants import STILL_AIR_M_S

TEMPERATURE_STEP_K = 0.25
REPAIR_SPEED_M_S = 0.15
"""Speed at which the cooling effect is solved to fill in a failure below it."""


def _speed_axis(top: float) -> NDArray[np.float64]:
    top = max(top, 0.2)
    points = np.concatenate(
        [
            [STILL_AIR_M_S],
            np.arange(0.12, 0.5, 0.02),
            np.arange(0.5, 1.0, 0.05),
            np.arange(1.0, top + 0.1, 0.1),
        ]
    )
    return np.unique(np.round(points[points <= top + 0.1], 4))


def _temperature_axis(values: NDArray[np.float64]) -> NDArray[np.float64]:
    step = TEMPERATURE_STEP_K
    low = np.floor(values.min() / step) * step - step
    high = np.ceil(values.max() / step) * step + step
    return np.round(np.arange(low, high + step / 2, step), 4)


@dataclass(frozen=True)
class CoolingEffect:
    """The cooling effect per cell, and which cells were filled in after a failure."""

    ce: NDArray[np.float64]
    filled: NDArray[np.bool_]
    method: str


def cooling_effect(
    air_c: NDArray[np.float64],
    radiant_c: NDArray[np.float64],
    relative_m_s: NDArray[np.float64],
    rh_pct: float,
    met: float,
    clo: float,
    method: str = "auto",
) -> CoolingEffect:
    """Return the cooling effect at each point (0 at or below 0.1 m/s).

    `method` is `direct`, `table`, or `auto` (the table when there are more
    moving cells than table points).
    """
    air = np.asarray(air_c, dtype=float)
    radiant = np.broadcast_to(np.asarray(radiant_c, dtype=float), air.shape)
    speed = np.broadcast_to(np.asarray(relative_m_s, dtype=float), air.shape)
    ce = np.zeros(air.shape)
    filled = np.zeros(air.shape, dtype=bool)
    moving = speed > STILL_AIR_M_S
    if not moving.any():
        return CoolingEffect(ce, filled, "none")
    a, r, v = air[moving], radiant[moving], speed[moving]
    axes = (_temperature_axis(a), _temperature_axis(r), _speed_axis(float(v.max())))
    table_size = int(np.prod([len(axis) for axis in axes]))
    use_table = method == "table" or (method == "auto" and a.size > table_size)
    if use_table:
        values, was_filled = _from_table(a, r, v, axes, rh_pct, met, clo)
    else:
        values, was_filled = _direct(a, r, v, rh_pct, met, clo)
    ce[moving] = values
    filled[moving] = was_filled
    return CoolingEffect(ce, filled, "table" if use_table else "direct")


def _solve(a, r, v, rh_pct, met, clo) -> NDArray[np.float64]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result = ce_direct(tdb=a, tr=r, vr=v, rh=rh_pct, met=met, clo=clo)
    return np.asarray(result.ce, dtype=float)


def _direct(a, r, v, rh_pct, met, clo) -> tuple[NDArray, NDArray]:
    values = _solve(a, r, v, rh_pct, met, clo)
    failed = values <= 0
    if failed.any():
        anchor_speed = np.maximum(v[failed], REPAIR_SPEED_M_S)
        anchor = _solve(a[failed], r[failed], anchor_speed, rh_pct, met, clo)
        share = np.clip(
            (v[failed] - STILL_AIR_M_S) / (anchor_speed - STILL_AIR_M_S), 0, 1
        )
        values[failed] = np.maximum(anchor, 0) * share
    return values, failed


def _from_table(a, r, v, axes, rh_pct, met, clo) -> tuple[NDArray, NDArray]:
    ta, tr, vs = axes
    grid = np.meshgrid(ta, tr, vs, indexing="ij")
    table = _solve(
        grid[0].ravel(), grid[1].ravel(), grid[2].ravel(), rh_pct, met, clo
    ).reshape(grid[0].shape)
    failed = (table <= 0) & (vs > STILL_AIR_M_S)
    if failed.any():
        for i, j in zip(*np.nonzero(failed.any(axis=2)), strict=True):
            column = table[i, j]
            bad = failed[i, j]
            good = ~bad & (vs > STILL_AIR_M_S)
            xs = np.concatenate([[STILL_AIR_M_S], vs[good]])
            ys = np.concatenate([[0.0], column[good]])
            column[bad] = np.interp(vs[bad], xs, ys)
    table[:, :, vs <= STILL_AIR_M_S] = 0.0
    interpolate = RegularGridInterpolator(axes, table, method="linear")
    values = interpolate(np.column_stack([a, r, v]))
    # A cell counts as filled if its speed is in a filled band of a nearby column.
    band_top = _failed_band_top(failed, vs)
    i = np.clip(np.searchsorted(ta, a) - 1, 0, len(ta) - 1)
    j = np.clip(np.searchsorted(tr, r) - 1, 0, len(tr) - 1)
    filled = v < np.maximum(band_top[i, j], band_top[np.minimum(i + 1, len(ta) - 1), j])
    return values, filled


def _failed_band_top(failed: NDArray[np.bool_], vs: NDArray[np.float64]) -> NDArray:
    """Return, per (ta, tr) column, the highest speed whose value had to be filled."""
    top = np.full(failed.shape[:2], STILL_AIR_M_S)
    for k, speed in enumerate(vs):
        top = np.where(failed[:, :, k], np.maximum(top, speed), top)
    return top
