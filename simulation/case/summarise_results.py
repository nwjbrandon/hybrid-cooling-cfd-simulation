"""Turn solved fields into slices, comfort scores and a summary."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from pythermalcomfort.models import set_tmp

from simulation.case.mesh_grid import grid_payload
from simulation.case.room_surfaces import room_surfaces, solar_rise_k
from simulation.case.slice_layers import SECTION, slice_layers, to_grid
from simulation.case.steady_state import heat_removed_w
from simulation.case.volume_file import Volume, write_volume
from simulation.case.volume_points import volume_sampling
from simulation.case.write_case import CasePlan
from simulation.comfort_metrics import (
    ADPI_TARGET_PCT,
    DELTA_T_LIMITS_K,
    DR_LIMITS_PCT,
    adpi_pct,
    draught_rate,
    floor_dissatisfied,
    operative_c,
    shares,
    vertical_dissatisfied,
)
from simulation.constants import (
    OCCUPIED_ZONE_M,
    TARGET_ROOM_C,
)
from simulation.radiant_field import mean_radiant_c, radiant_asymmetry
from simulation.room_comfort import room_comfort

SLICE_FIELDS = ("temp", "speed", "pmv", "pmv_adjusted", "mrt", "dr", "t_op")
MRT_CHUNK = 20_000
SET_SAMPLE = 3_000
ANKLE_M, SEATED_HEAD_M = 0.1, 1.1


@dataclass(frozen=True)
class SolvedFields:
    """Cell values on the air cells, in the order of `plan.selection.fluid`.

    `k` (turbulent kinetic energy) feeds the draught rate; without it, draught
    isn't scored.
    """

    air_c: NDArray[np.float64]
    velocity: NDArray[np.float64]
    k: NDArray[np.float64] | None = None


def summarise(
    plan: CasePlan, fields: SolvedFields, exhaust_c: float
) -> tuple[dict, dict]:
    """Return the slices for the viewer and the run's summary.

    Comfort uses the mean radiant temperature at each point, from the room's
    surfaces at their solved temperatures, plus the sun on people in its beam.
    """
    grid = plan.grid
    centres = grid.centres()[plan.selection.fluid]
    index = grid.indices(centres)
    speed = np.linalg.norm(fields.velocity, axis=1)
    occupied = (centres[:, 2] >= OCCUPIED_ZONE_M[0]) & (
        centres[:, 2] <= OCCUPIED_ZONE_M[1]
    )
    surfaces, beams = room_surfaces(plan, fields.air_c)
    turbulence = fields.k if fields.k is not None else np.full(len(speed), np.nan)

    def mrt_for(mask: NDArray[np.bool_]) -> NDArray[np.float64]:
        points = centres[mask]
        values = np.empty(len(points))
        for start in range(0, len(points), MRT_CHUNK):
            chunk = points[start : start + MRT_CHUNK]
            values[start : start + MRT_CHUNK] = mean_radiant_c(chunk, surfaces)
        return values + solar_rise_k(points, beams)

    def comfort(mask: NDArray[np.bool_]) -> dict[str, NDArray]:
        radiant_c = mrt_for(mask)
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
            "mrt": radiant_c,
            "dr": draught_rate(fields.air_c[mask], speed[mask], turbulence[mask]),
            "t_op": operative_c(fields.air_c[mask], radiant_c, speed[mask]),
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
    envelope = envelope_gain_w(plan, fields.air_c)
    added = plan.selection.fixed_heat_w() + sum(envelope.values())
    summary = {
        "cells": len(plan.selection.fluid),
        "cell_size_m": round(max(grid.spacing), 3),
        "cell_size_min_m": round(min(float(grid.sizes(a).min()) for a in range(3)), 3),
        "radiant_c": round(float(np.mean(occupied_values["mrt"])), 2),
        "exhaust_c": round(exhaust_c, 2),
        "energy": {
            "removed_w": round(removed),
            "added_w": round(added),
            "envelope_w": {name: round(w) for name, w in envelope.items()},
            "error_pct": round(100 * (removed - added) / added, 1) if added else 0.0,
        },
        "occupied": {
            **_stats(occupied_values),
            "pct_above_target": _pct(occupied_values["temp"] > TARGET_ROOM_C),
        },
        "heights": heights,
        "metrics": _metrics(
            plan, fields, centres, speed, occupied, occupied_values, surfaces
        ),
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


def _spread(values: NDArray[np.float64]) -> dict[str, float] | None:
    if not np.isfinite(values).any():
        return None
    return {
        "min": round(float(np.nanmin(values)), 2),
        "mean": round(float(np.nanmean(values)), 2),
        "max": round(float(np.nanmax(values)), 2),
    }


def _metrics(
    plan: CasePlan,
    fields: SolvedFields,
    centres: NDArray[np.float64],
    speed: NDArray[np.float64],
    occupied: NDArray[np.bool_],
    values: dict[str, NDArray],
    surfaces: list,
) -> dict:
    """Return the local discomfort and other metrics over the occupied zone."""
    sample = np.random.default_rng(0).choice(
        np.flatnonzero(occupied), min(SET_SAMPLE, int(occupied.sum())), replace=False
    )
    set_c = _set_temperature(
        plan,
        fields.air_c[sample],
        mean_radiant_c(centres[sample], surfaces),
        speed[sample],
    )
    points = [np.asarray(p) for p in plan.monitor_points_cached]
    asymmetry = [radiant_asymmetry(p, surfaces) for p in points]
    return {
        "mrt_c": _spread(values["mrt"]),
        "operative_c": _spread(values["t_op"]),
        "draught": _draught(values["dr"], fields.k is not None),
        "head_ankle": _head_ankle_stats(_head_ankle(plan, fields)),
        "floor": [
            {
                "surface": s.name,
                "temperature_c": round(s.temperature_c, 2),
                "dissatisfied_pct": round(
                    float(floor_dissatisfied(s.temperature_c)), 1
                ),
            }
            for s in surfaces
            if "floor" in s.name
        ],
        "asymmetry": {
            "vertical_max_k": round(max(a["vertical_k"] for a in asymmetry), 2),
            "horizontal_max_k": round(max(a["horizontal_k"] for a in asymmetry), 2),
            "limits_k": {"warm_ceiling": 5.0, "cool_wall": 10.0},
        },
        "set_c": _spread(set_c),
        "adpi_pct": adpi_pct(
            values["temp"], values["speed"], float(values["temp"].mean())
        ),
        "adpi_target_pct": ADPI_TARGET_PCT,
        "mrt_method": "sphere angle factors (ISO 7726 body factors to verify)",
    }


def _draught(dr: NDArray[np.float64], scored: bool) -> dict:
    result: dict = {**shares(dr, DR_LIMITS_PCT), "scored": scored}
    result["max_pct"] = (
        round(float(np.nanmax(dr)), 1) if np.isfinite(dr).any() else None
    )
    return result


def _head_ankle_stats(delta_t: NDArray[np.float64]) -> dict:
    if not len(delta_t):
        return {"max_k": None}
    result: dict = {"max_k": round(float(delta_t.max()), 2)}
    for limit in DELTA_T_LIMITS_K:
        result[f"pct_under_{limit:g}_k"] = round(
            100 * float((delta_t < limit).mean()), 1
        )
    dissatisfied = float(vertical_dissatisfied(delta_t).max())
    result["max_dissatisfied_pct"] = round(dissatisfied, 1)
    return result


def _set_temperature(
    plan: CasePlan,
    air_c: NDArray[np.float64],
    radiant_c: NDArray[np.float64],
    speed: NDArray[np.float64],
) -> NDArray[np.float64]:
    """Return SET for a sample of occupied cells (root finding per cell is slow)."""
    if not len(air_c):
        return np.array([np.nan])
    result = set_tmp(
        tdb=air_c,
        tr=radiant_c,
        v=np.maximum(speed, 0.1),
        rh=plan.scenario.rh_pct,
        met=plan.scenario.met,
        clo=plan.scenario.clo,
        limit_inputs=False,
        round_output=False,
    )
    return np.asarray(result.set, dtype=float)


def _head_ankle(plan: CasePlan, fields: SolvedFields) -> NDArray[np.float64]:
    """Return seated head (1.1 m) minus ankle (0.1 m) air temperature per column."""
    grid = plan.grid
    nx, ny, _ = grid.counts
    z = grid.lines(2)
    low = int(np.searchsorted(z, ANKLE_M, side="right")) - 1
    high = int(np.searchsorted(z, SEATED_HEAD_M, side="right")) - 1
    labels = plan.selection.fluid
    layer = labels // (nx * ny)
    column = labels % (nx * ny)
    ankle = dict(
        zip(
            column[layer == low].tolist(),
            fields.air_c[layer == low].tolist(),
            strict=True,
        )
    )
    head = zip(
        column[layer == high].tolist(),
        fields.air_c[layer == high].tolist(),
        strict=True,
    )
    return np.array([t - ankle[c] for c, t in head if c in ankle], dtype=float)


def envelope_gain_w(plan: CasePlan, air_c: NDArray[np.float64]) -> dict[str, float]:
    """Return each wall and glazing zone's heat gain from the solved air beside it."""
    position = {label: i for i, label in enumerate(plan.selection.fluid.tolist())}
    volumes = plan.grid.volumes()
    gains = {}
    for zone in plan.selection.envelope:
        rows = [position[label] for label in zone.labels.tolist()]
        mean = float(np.average(air_c[rows], weights=volumes[zone.labels]))
        gains[zone.name] = zone.ua_w_k * (zone.outdoor_c - mean)
    return gains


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
