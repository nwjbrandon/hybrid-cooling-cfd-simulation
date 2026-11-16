"""Describe the mesh as the pipeline builds it, for the page's step view.

`mesh.json.gz` is written twice: once the grid and cells are picked, before
OpenFOAM runs, and again after meshing with the size of every patch.
"""

import gzip
import json
from pathlib import Path

import numpy as np

from simulation.case.mesh_grid import grid_payload
from simulation.case.slice_layers import SECTION, slice_layers
from simulation.case.write_case import CasePlan

MESH_FILE = "mesh.json.gz"

# Cell kinds, in the order the page's legend lists them. A cell in several zones
# shows the last that applies: a fan disc over a person zone shows as fan.
(
    REMOVED,
    AIR,
    PEOPLE,
    LIGHTS,
    EQUIPMENT,
    FAN_MOTOR,
    WALL,
    FAN,
    DIFFUSER_JET,
    SUN,
    RADIANT,
) = range(11)
KIND_NAMES = [
    "removed",
    "air",
    "people",
    "lights",
    "equipment",
    "fan motor",
    "external wall",
    "fan",
    "diffuser jet",
    "sun on the floor",
    "radiant on surfaces",
]
_HEAT_KINDS = {
    "people": PEOPLE,
    "lights": LIGHTS,
    "equipment": EQUIPMENT,
    "fan": FAN_MOTOR,
}


def cell_kinds(plan: CasePlan) -> np.ndarray:
    """Return a kind code for every grid cell, in label order."""
    kinds = np.full(plan.grid.cell_count, REMOVED, dtype=np.int8)
    kinds[plan.selection.fluid] = AIR
    for surface in plan.selection.surfaces:
        kinds[surface.labels] = SUN if surface.kind == "sun" else RADIANT
    heat_kinds = [_HEAT_KINDS[h.kind] for h in plan.loads.heat]
    for zone, kind in zip(plan.selection.heat, heat_kinds, strict=True):
        kinds[zone.labels] = kind
    for zone in plan.selection.envelope:
        kinds[zone.labels] = WALL
    for zone in plan.selection.fans:
        kinds[zone.labels] = FAN
    devices = plan.selection.devices
    for zone in [*devices.momentum, *devices.velocity] if devices else []:
        kinds[zone.labels] = FAN if zone.name.startswith("fan_") else DIFFUSER_JET
    return kinds


def write_mesh_preview(
    plan: CasePlan, run_dir: Path, patch_faces: dict[str, int] | None = None
) -> None:
    """Write the grid, each slice's cell kinds, the source zones and the patches."""
    grid = plan.grid
    kinds = cell_kinds(plan)
    index = grid.indices(grid.centres())
    layers: dict[str, list[int]] = {}
    section_y = 0.0
    for layer in slice_layers(grid, plan.room):
        mask, flat = layer.pick(index)
        values = np.zeros(layer.size, dtype=np.int8)
        values[flat] = kinds[mask]
        layers[layer.key] = values.tolist()
        if layer.key == SECTION:
            section_y = layer.position
    preview = {
        "grid": {**grid_payload(grid), "cells": grid.cell_count},
        "kinds": KIND_NAMES,
        "layers": layers,
        "section_y": section_y,
        "air_cells": len(plan.selection.fluid),
        "removed_cells": grid.cell_count - len(plan.selection.fluid),
        "sources": [
            {
                "name": load.name,
                "kind": load.kind,
                "watts": round(load.watts, 1),
                "convective_w": round(zone.watts, 1),
                "radiant_w": round(load.radiant_w, 1),
                "cells": len(zone.labels),
            }
            for zone, load in zip(plan.selection.heat, plan.loads.heat, strict=True)
        ]
        + [
            {
                "name": f"External wall {z.edge} ({z.part})",
                "kind": "wall",
                "ua_w_k": round(z.ua_w_k, 2),
                "watts": round(z.ua_w_k * (z.outdoor_c - plan.zone.room_c), 1),
                "cells": len(z.labels),
            }
            for z in plan.selection.envelope
        ]
        + [
            {
                "name": s.name.replace("_", " "),
                "kind": s.kind,
                "watts": round(s.watts, 1),
                "cells": len(s.labels),
            }
            for s in plan.selection.surfaces
        ],
        "fans": [
            {
                "name": fan.name,
                "cells": len(zone.labels),
                "speed_m_s": round(float(np.linalg.norm(zone.velocity)), 2),
            }
            for zone, fan in zip(
                plan.selection.fans,
                plan.loads.fans if plan.selection.fans else [],
                strict=True,
            )
        ],
        "devices": [
            {
                "name": zone.name,
                "device": zone.device,
                "cells": len(zone.labels),
                "force_n": [round(f, 4) for f in zone.force_n],
            }
            for zone in (
                plan.selection.devices.momentum if plan.selection.devices else []
            )
        ]
        + [
            {
                "name": zone.name,
                "device": zone.device,
                "cells": len(zone.labels),
                "velocity_m_s": [round(v, 3) for v in zone.velocity],
            }
            for zone in (
                plan.selection.devices.velocity if plan.selection.devices else []
            )
        ],
        "thrust_fans": [
            {
                "name": fan.name,
                "kind": fan.kind,
                "thrust_n": round(fan.thrust_n, 4),
                "swirl_n": round(fan.swirl_n, 4),
                "calibrated": fan.calibrated,
            }
            for fan in plan.loads.fans
        ]
        if plan.room.fan_model == "thrust"
        else [],
        "warnings": plan.selection.devices.warnings if plan.selection.devices else [],
        "patches": patch_faces,
        "estimate_c": round(plan.zone.room_c, 2),
        "max_iterations": plan.max_iterations,
    }
    with gzip.open(run_dir / MESH_FILE, "wt") as file:
        json.dump(preview, file, separators=(",", ":"))
