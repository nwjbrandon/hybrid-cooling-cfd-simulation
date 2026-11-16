"""Turn solved fields into slices, comfort scores and a summary."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from simulation.case.mesh_grid import grid_payload
from simulation.case.slice_layers import SECTION, slice_layers, to_grid
from simulation.case.steady_state import heat_removed_w
from simulation.case.volume_file import Volume, write_volume
from simulation.case.volume_points import volume_sampling
from simulation.case.write_case import CasePlan
from simulation.constants import (
    OCCUPIED_ZONE_M,
    TARGET_ROOM_C,
)
from simulation.mean_radiant import mean_radiant_c
from simulation.room_comfort import room_comfort

SLICE_FIELDS = ("temp", "speed", "pmv", "pmv_adjusted")


@dataclass(frozen=True)
class SolvedFields:
    """Cell values on the air cells, in the order of `plan.selection.fluid`."""

    air_c: NDArray[np.float64]
    velocity: NDArray[np.float64]


def summarise(
    plan: CasePlan, fields: SolvedFields, exhaust_c: float
) -> tuple[dict, dict]:
    """Return the slices for the viewer and the run's summary.

    Comfort uses one mean radiant temperature for the room, from its surfaces and
    the mean air temperature in the occupied zone.
    """
    grid = plan.grid
    centres = grid.centres()[plan.selection.fluid]
    index = grid.indices(centres)
    speed = np.linalg.norm(fields.velocity, axis=1)
    occupied = (centres[:, 2] >= OCCUPIED_ZONE_M[0]) & (
        centres[:, 2] <= OCCUPIED_ZONE_M[1]
    )
    radiant_c = mean_radiant_c(
        plan.room, plan.scenario.outdoor_c, float(fields.air_c[occupied].mean())
    )

    def comfort(mask: NDArray[np.bool_]) -> dict[str, NDArray]:
        scores = room_comfort(
            fields.air_c[mask],
            radiant_c,
            speed[mask],
            plan.scenario.rh_pct,
            plan.scenario.met,
            plan.scenario.clo,
            fans_controlled=plan.scenario.fans_controlled,
        )
        # Out of a model's range, PMV isn't a score: the viewer hatches these cells.
        return {
            "temp": fields.air_c[mask],
            "speed": speed[mask],
            "pmv": np.where(scores.iso_valid, scores.pmv, np.nan),
            "pmv_adjusted": np.where(scores.ashrae_valid, scores.pmv_adjusted, np.nan),
            "ce_filled": scores.ce_filled,
        }

    slices: dict = {
        "grid": grid_payload(grid),
        "plan": {},
        "section": None,
    }
    heights: dict[str, dict] = {}
    for layer in slice_layers(grid, plan.room):
        mask, flat = layer.pick(index)
        values = comfort(mask)
        fields_out = {
            name: to_grid(flat, values[name], layer.size) for name in SLICE_FIELDS
        }
        fields_out["ux"] = to_grid(flat, fields.velocity[mask, 0], layer.size)
        if layer.key == SECTION:
            fields_out["uz"] = to_grid(flat, fields.velocity[mask, 2], layer.size)
            slices["section"] = {"y": layer.position, "fields": fields_out}
        else:
            fields_out["uy"] = to_grid(flat, fields.velocity[mask, 1], layer.size)
            slices["plan"][layer.key] = fields_out
            above = layer.position > OCCUPIED_ZONE_M[1]
            heights[layer.key] = _stats(values, comfort_shares=not above)
            if above:
                heights[layer.key]["above_occupied_zone"] = True

    occupied_values = comfort(occupied)
    removed = heat_removed_w(exhaust_c, plan.loads.supplies)
    added = sum(zone.watts for zone in plan.selection.heat)
    summary = {
        "cells": len(plan.selection.fluid),
        "cell_size_m": round(max(grid.spacing), 3),
        "cell_size_min_m": round(min(float(grid.sizes(a).min()) for a in range(3)), 3),
        "radiant_c": round(radiant_c, 2),
        "exhaust_c": round(exhaust_c, 2),
        "energy": {
            "removed_w": round(removed),
            "added_w": round(added),
            "error_pct": round(100 * (removed - added) / added, 1) if added else 0.0,
        },
        "occupied": {
            **_stats(occupied_values),
            "pct_above_target": _pct(occupied_values["temp"] > TARGET_ROOM_C),
        },
        "heights": heights,
        "comfort": {
            "pmv": "ISO 7730",
            "pmv_adjusted": "ASHRAE 55-2023, elevated air speed",
            "rh_pct": plan.scenario.rh_pct,
            "met": plan.scenario.met,
            "clo": plan.scenario.clo,
            "fans_controlled": plan.scenario.fans_controlled,
            "ce_filled_cells": int(occupied_values["ce_filled"].sum()),
        },
    }
    return slices, summary


def write_final_volume(plan: CasePlan, fields: SolvedFields, path: Path) -> None:
    """Write the final result at full resolution, every air cell, for the 3D replay."""
    grid = plan.grid
    sampling = volume_sampling(grid, plan.selection.fluid, full_limit=10**12)
    write_volume(
        path,
        Volume(
            x=sampling.x,
            y=sampling.y,
            z=sampling.z,
            temperature_c=sampling.dense(fields.air_c),
            velocity=sampling.dense(fields.velocity),
        ),
    )


def _stats(values: dict[str, NDArray], comfort_shares: bool = True) -> dict:
    def spread(array: NDArray[np.float64]) -> dict[str, float]:
        finite = array[np.isfinite(array)]
        if not len(finite):
            return {"min": 0.0, "mean": 0.0, "max": 0.0}
        return {
            "min": round(float(finite.min()), 2),
            "mean": round(float(finite.mean()), 2),
            "max": round(float(finite.max()), 2),
        }

    plain, adjusted = values["pmv"], values["pmv_adjusted"]
    stats = {
        "air_c": spread(values["temp"]),
        "speed_m_s": spread(values["speed"]),
        "pmv": spread(plain),
        "pmv_adjusted": spread(adjusted),
    }
    if not comfort_shares:
        return stats

    # Shares are of every cell; cells outside a model's range are their own share.
    def within(array: NDArray[np.float64], limit: float) -> float:
        return _pct(np.abs(np.nan_to_num(array, nan=np.inf)) <= limit)

    return {
        **stats,
        "pmv_iso": {
            "pct_a": within(plain, 0.2),
            "pct_b": within(plain, 0.5),
            "pct_c": within(plain, 0.7),
            "pct_out_of_range": _pct(~np.isfinite(plain)),
        },
        "pmv_ashrae": {
            "pct_within_0_5": within(adjusted, 0.5),
            "pct_out_of_range": _pct(~np.isfinite(adjusted)),
        },
        "pct_pmv_adjusted_within_0_5": within(adjusted, 0.5),
        "pct_pmv_adjusted_within_1": within(adjusted, 1),
        "pct_pmv_within_1": within(plain, 1),
    }


def _pct(mask: NDArray[np.bool_]) -> float:
    return round(100 * float(mask.mean()), 1) if mask.size else 0.0
