"""Turn solved fields into slices, comfort scores and a summary."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from pythermalcomfort.models import set_tmp

from simulation.case.mesh_grid import grid_payload, inside_polygon
from simulation.case.room_surfaces import room_surfaces, solar_rise_k
from simulation.case.slice_layers import SECTION, slice_layers, to_grid
from simulation.case.solids import occupied_cells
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
    utci_c,
    vertical_dissatisfied,
    wbgt_indoor_c,
)
from simulation.constants import (
    OCCUPIED_ZONE_M,
    TALL_ROOM_M,
    TARGET_ROOM_C,
)
from simulation.humidity import local_rh
from simulation.openings import buoyancy_exchange_m3_s
from simulation.radiant_field import mean_radiant_c, radiant_asymmetry
from simulation.room import Room
from simulation.room_comfort import room_comfort

SLICE_FIELDS = (
    "temp",
    "speed",
    "pmv",
    "pmv_adjusted",
    "mrt",
    "dr",
    "t_op",
    "co2",
    "age",
    "rh",
)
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
    scalars: dict[str, NDArray[np.float64]] | None = None
    """CO2 (ppm above outdoor), age (s) and moisture (g/kg above supply), if solved."""
    exhaust_co2_ppm: float | None = None
    openings: list[dict] | None = None
    """Per open opening: name, exchange_m3_s, net_m3_s, heat_w (out of the room)."""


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
    # O2 openings' buffers are outdoor air: shown, but left out of every statistic.
    in_room = ~np.isin(plan.selection.fluid, plan.selection.outside)
    # Measured from the floor under each cell: the ground, a level or a tier.
    occupied = occupied_cells(plan.room, centres) & in_room
    surfaces, beams = room_surfaces(plan, fields.air_c)
    scalars = fields.scalars or {}
    nothing = np.full(len(speed), np.nan)
    if "h2o" in scalars:
        rh = local_rh(fields.air_c, scalars["h2o"], plan.scenario.rh_pct, occupied)
    else:
        rh = np.full(len(speed), plan.scenario.rh_pct)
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
            rh[mask],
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
            # ppm including outdoor air, as the page and the summary show it
            "co2": scalars.get("co2", nothing)[mask] + plan.scenario.outdoor_co2_ppm,
            "age": scalars.get("age", nothing)[mask],
            "rh": rh[mask],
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
            room_part = in_room[mask]
            heights[layer.key] = _stats(
                {name: v[room_part] for name, v in values.items()},
                comfort_shares=not above,
            )
            if above:
                heights[layer.key]["above_occupied_zone"] = True

    occupied_values = comfort(occupied)
    removed = heat_removed_w(exhaust_c, plan.loads.supplies, plan.loads.air.rho_cp)
    removed += sum(o["heat_w"] for o in fields.openings or [])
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
        **(
            {"regions": _regions(plan.room, centres[occupied], occupied_values)}
            if plan.room.regions
            else {}
        ),
        **(
            {
                "cabin": {
                    "kind": plan.room.kind,
                    "pressure_kpa": plan.scenario.cabin_pressure_kpa,
                    "density_kg_m3": round(plan.loads.air.density_kg_m3, 3),
                    # PMV was derived at sea level; corrected in flight later [Pang14].
                    "pmv_label": "sea-level PMV"
                    if plan.scenario.cabin_pressure_kpa
                    else "PMV",
                    "seats": _seats(plan.room, centres[occupied], occupied_values),
                }
            }
            if plan.room.kind != "room"
            else {}
        ),
        "stratification": _stratification(
            plan, centres[in_room], fields.air_c[in_room], occupied_values["temp"]
        ),
        **(
            {"openings": _openings(plan, fields, centres, in_room)}
            if fields.openings
            else {}
        ),
        "estimate": {
            "room_c": round(plan.zone.room_c, 2),
            "spare_w": round(plan.zone.spare_w),
            "supply_c": round(plan.zone.supply_c, 2),
            "target_room_c": plan.scenario.target_room_c,
        },
        "devices": _devices(plan, centres[occupied], occupied_values),
        "air_quality": _air_quality(plan, fields, occupied_values),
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


ROOF_SPACE_M = 2.0
"""The roof space is the top 2 m under the ceiling, in rooms taller than 6 m."""


def _regions(room: Room, centres: NDArray, values: dict[str, NDArray]) -> dict:
    """Return each region's occupied air, speed and PMV (a terminal's spaces)."""
    found = {}
    for region in room.regions:
        mask = inside_polygon(centres, region.polygon)
        if region.z_m is not None:
            mask &= (centres[:, 2] >= region.z_m[0]) & (centres[:, 2] <= region.z_m[1])
        if not mask.any():
            continue
        found[region.name] = {
            "cells": int(mask.sum()),
            "air_c": round(float(np.nanmean(values["temp"][mask])), 2),
            "speed_m_s": round(float(np.nanmean(values["speed"][mask])), 3),
            "pmv_adjusted": round(float(np.nanmean(values["pmv_adjusted"][mask])), 2),
            "co2_ppm": round(float(np.nanmean(values["co2"][mask])), 1),
        }
    return found


HEAD_BAND_M = (0.25, 0.15)
"""Below and above the top of a seated passenger's box: the breathing zone."""
ANKLE_BAND_M = (0.05, 0.25)
ANKLE_FALLBACK_M = 0.7


def _seats(room: Room, centres: NDArray, values: dict[str, NDArray]) -> list[dict]:
    """Return each seated group's air at head and ankle, CO2, age and draught.

    Ventilation in cabins is specified per person, so it is reported per seat
    (part 14); the head-ankle difference is ASHRAE 161's vertical check.
    """
    seats = []
    for group in room.people:
        (x0, y0, z0), (x1, y1, z1) = group.bounds()
        plan = (
            (centres[:, 0] >= x0)
            & (centres[:, 0] <= x1)
            & (centres[:, 1] >= y0)
            & (centres[:, 1] <= y1)
        )
        head = plan & (centres[:, 2] >= z1 - HEAD_BAND_M[0])
        head &= centres[:, 2] <= z1 + HEAD_BAND_M[1]
        ankle = plan & (centres[:, 2] >= z0 + ANKLE_BAND_M[0])
        ankle &= centres[:, 2] <= z0 + ANKLE_BAND_M[1]
        if not ankle.any() and plan.any():
            # Under a seat pan the floor layer can be solid (a one-cell crevice):
            # the lowest air beside the legs stands in for the ankles.
            lowest = float(centres[plan, 2].min())
            if lowest <= z0 + ANKLE_FALLBACK_M:
                ankle = plan & (centres[:, 2] <= lowest + 1e-6)
        if not head.any() or not ankle.any():
            continue

        def mean(name: str, mask: NDArray) -> float:
            return round(float(np.nanmean(values[name][mask])), 2)

        segments = _segments(room, group, plan, centres, values)
        seats.append(
            {
                **({"segments": segments} if segments else {}),
                "name": group.name,
                "head_c": mean("temp", head),
                "ankle_c": mean("temp", ankle),
                "head_ankle_k": round(mean("temp", head) - mean("temp", ankle), 2),
                "operative_c": mean("t_op", head),
                "co2_ppm": mean("co2", head),
                "age_s": mean("age", head),
                "speed_max_m_s": round(
                    float(np.nanmax(values["speed"][plan & head])), 3
                ),
            }
        )
    return seats


def _segments(room, group, plan, centres, values) -> list[dict]:
    """Return a car occupant's equivalent temperature per body segment (part 15)."""
    if room.kind != "car":
        return []
    from dataclasses import asdict

    from simulation.equivalent_temperature import SEGMENT_HEIGHTS, segments

    z0 = group.bounds()[0][2]
    conditions = {}
    for name, (low, high) in SEGMENT_HEIGHTS.items():
        band = plan & (centres[:, 2] >= z0 + low) & (centres[:, 2] <= z0 + high)
        if not band.any():
            band = plan  # a band thinner than the cells: the occupant's air
        conditions[name] = (
            float(np.nanmean(values["temp"][band])),
            float(np.nanmean(values["mrt"][band])),
            float(np.nanmean(values["speed"][band])),
        )
    return [asdict(s) for s in segments(conditions)]


def _stratification(
    plan: CasePlan,
    centres: NDArray[np.float64],
    air_c: NDArray[np.float64],
    occupied_c: NDArray[np.float64],
) -> dict:
    """Return the mean air temperature by height, and for tall rooms the roof space.

    Stratified cooling is judged on the occupied zone against the warm air left
    under the roof (part 07), so a tall room reports both. Volume-weighted
    means over 0.5 m bands (1 m in a room taller than 6 m).
    """
    height = plan.room.height_m
    tall = height > TALL_ROOM_M
    band = 1.0 if tall else 0.5
    edges = np.arange(0.0, height + band, band)
    labels = plan.selection.fluid[
        ~np.isin(plan.selection.fluid, plan.selection.outside)
    ]
    volumes = plan.grid.volumes()[labels]
    which = np.clip(np.digitize(centres[:, 2], edges) - 1, 0, len(edges) - 2)
    profile = []
    for k in range(len(edges) - 1):
        rows = which == k
        if rows.any():
            mean = float(np.average(air_c[rows], weights=volumes[rows]))
            profile.append(
                [round(float((edges[k] + edges[k + 1]) / 2), 2), round(mean, 2)]
            )
    result: dict = {"profile": profile, "band_m": band}
    if tall:
        roof = centres[:, 2] >= height - ROOF_SPACE_M
        roof_c = float(np.average(air_c[roof], weights=volumes[roof]))
        occupied = float(np.mean(occupied_c)) if len(occupied_c) else float("nan")
        result |= {
            "roof_space_c": round(roof_c, 2),
            "occupied_c": round(occupied, 2),
            "difference_k": round(roof_c - occupied, 2),
        }
    return result


def _air_quality(plan: CasePlan, fields: SolvedFields, values: dict) -> dict | None:
    """Return CO2, age of air and humidity over the occupied zone."""
    if not fields.scalars:
        return None
    outdoor = plan.scenario.outdoor_co2_ppm
    flow = plan.loads.supply_flow_m3_s()
    labels = np.setdiff1d(plan.selection.fluid, plan.selection.outside)
    volume = float(plan.grid.volumes()[labels].sum())
    nominal_s = volume / flow if flow > 0 else None
    age = values["age"]
    mean_age = float(np.nanmean(age)) if np.isfinite(age).any() else None
    co2 = values["co2"]
    return {
        "co2_ppm": _spread(co2),
        "outdoor_co2_ppm": outdoor,
        "exhaust_co2_ppm": (
            round(fields.exhaust_co2_ppm + outdoor, 1)
            if fields.exhaust_co2_ppm is not None
            else None
        ),
        "steady_state_co2_ppm": round(
            outdoor
            + sum(p.co2_m3_s for p in plan.loads.people)
            / max(plan.loads.outdoor_air_fraction * flow, 1e-9)
            * 1e6,
            1,
        ),
        "age_s": _spread(age),
        "nominal_time_constant_s": round(nominal_s, 1) if nominal_s else None,
        "air_change_effectiveness": (
            round(nominal_s / mean_age, 3) if nominal_s and mean_age else None
        ),
        "rh_pct": _spread(values["rh"]),
    }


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
        **({"heat_stress": _heat_stress(values)} if plan.room.semi_outdoor else {}),
    }


def _heat_stress(values: dict[str, NDArray]) -> dict:
    """Return UTCI and WBGT over the occupied zone, for semi-outdoor rooms (C44)."""
    args = (values["temp"], values["mrt"], values["speed"], values["rh"])
    return {
        "utci_c": _spread(utci_c(*args)),
        "wbgt_c": _spread(wbgt_indoor_c(*args)),
        "method": "UTCI with the local speed scaled to 10 m by the log law; WBGT "
        "without sun, the natural wet bulb taken as the psychrometric one",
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
    layer = np.where(np.isin(labels, plan.selection.outside), -1, layer)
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


def _openings(
    plan: CasePlan,
    fields: SolvedFields,
    centres: NDArray[np.float64],
    in_room: NDArray[np.bool_],
) -> list[dict]:
    """Return each opening's flows with its neutral plane and the door formula.

    The neutral plane is where the outward speed in the room's cells against
    the opening changes sign, low to high. The formula is the buoyancy exchange
    (C_d / 3) W sqrt(g' H^3) [LaneSerff87] between the air beside the opening,
    inside, and outdoors.
    """
    results = []
    flows = {o["name"]: o for o in fields.openings or []}
    for shape in plan.openings:
        flow = flows.get(shape.opening.name)
        if flow is None:
            continue
        across = 0 if abs(shape.outward[0]) > abs(shape.outward[1]) else 1
        along = 1 - across
        local = plan.grid.local_size(across, shape.low[across])
        near = (
            in_room
            & (np.abs(centres[:, across] - shape.low[across]) <= 0.6 * local)
            & (centres[:, along] >= shape.low[along])
            & (centres[:, along] <= shape.high[along])
            & (centres[:, 2] <= shape.high[2])
        )
        outward = fields.velocity[near] @ np.array([*shape.outward, 0.0])
        heights = np.unique(np.round(centres[near, 2], 6))
        profile = [
            float(outward[np.isclose(centres[near, 2], z)].mean()) for z in heights
        ]
        neutral = None
        for k in range(1, len(profile)):
            if (profile[k - 1] < 0) != (profile[k] < 0):
                share = profile[k - 1] / (profile[k - 1] - profile[k])
                neutral = heights[k - 1] + share * (heights[k] - heights[k - 1])
                break
        inside_c = float(fields.air_c[near].mean()) if near.any() else plan.zone.room_c
        beyond = shape.opening.beyond_c(plan.loads.outdoor_c)
        formula = buoyancy_exchange_m3_s(
            shape.opening.width_m(), shape.opening.height_m(), inside_c, beyond
        )
        results.append(
            {
                **flow,
                "inside_c": round(inside_c, 2),
                "outdoor_c": beyond,
                "neutral_plane_m": None if neutral is None else round(neutral, 2),
                "formula_exchange_m3_s": round(formula, 4),
                # An air curtain is scored by the share of the open door's
                # exchange it stops [FrankLinden14].
                **(
                    {
                        "curtain_effectiveness": round(
                            1 - flow["exchange_m3_s"] / formula, 3
                        )
                    }
                    if shape.opening.air_curtain and formula > 0
                    else {}
                ),
            }
        )
    return results


DEVICE_REACH_M = 1.5
"""How far in plan from a device its occupied cells count as "under it"."""
DUMPING_COLD_K, DUMPING_SPEED_M_S, DUMPING_SHARE_PCT = 2.0, 0.3, 10.0


def _devices(
    plan: CasePlan, centres: NDArray[np.float64], values: dict[str, NDArray]
) -> dict:
    """Return, per diffuser and running fan, the comfort in the occupied cells near it.

    Near means within 1.5 m in plan (or the device's own half-size plus 1 m, or
    a fan's diameter, if larger). A diffuser "dumps" when over 10 % of those
    cells are 2 K colder than the occupied mean and moving faster than 0.3 m/s
    (our rule, part 09); only a supply above the occupied zone can dump.
    """
    mean = float(np.mean(values["temp"])) if len(values["temp"]) else 0.0

    def near(centre, reach: float) -> NDArray[np.bool_]:
        offset = centres[:, :2] - np.asarray(centre[:2])
        return np.hypot(offset[:, 0], offset[:, 1]) <= reach

    supplies = []
    for supply in plan.loads.supplies:
        mask = near(supply.centre, max(DEVICE_REACH_M, max(supply.size[:2]) / 2 + 1.0))
        if not mask.any():
            continue
        dr = values["dr"][mask]
        cold = (values["temp"][mask] < mean - DUMPING_COLD_K) & (
            values["speed"][mask] > DUMPING_SPEED_M_S
        )
        dumping_pct = 100 * float(cold.mean())
        # Only a supply above the occupied zone can dump: floor tiles, displacement
        # and under-seat supplies put cold air low on purpose.
        falls = supply.centre[2] > OCCUPIED_ZONE_M[1]
        supplies.append(
            {
                "name": supply.name,
                "draught_max_pct": round(float(np.nanmax(dr)), 1)
                if np.isfinite(dr).any()
                else None,
                "speed_max_m_s": round(float(values["speed"][mask].max()), 2),
                "air_min_c": round(float(values["temp"][mask].min()), 2),
                "dumping_pct": round(dumping_pct, 1),
                "dumping": falls and dumping_pct > DUMPING_SHARE_PCT,
            }
        )
    fans = []
    for fan in plan.loads.fans:
        mask = near(fan.centre, max(DEVICE_REACH_M, fan.diameter_m))
        if not mask.any():
            continue
        adjusted = values["pmv_adjusted"][mask]
        fans.append(
            {
                "name": fan.name,
                "speed_max_m_s": round(float(values["speed"][mask].max()), 2),
                "speed_mean_m_s": round(float(values["speed"][mask].mean()), 2),
                "pct_within_0_5": _pct(np.abs(np.nan_to_num(adjusted, nan=9)) <= 0.5),
                "pct_out_of_range": _pct(~np.isfinite(adjusted)),
            }
        )
    return {"supplies": supplies, "fans": fans}
