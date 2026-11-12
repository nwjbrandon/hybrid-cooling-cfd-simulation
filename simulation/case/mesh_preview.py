"""Describe the mesh as the pipeline builds it, for the page's step view.

`mesh.json.gz` is written twice: once the grid and cells are picked, before
OpenFOAM runs, and again after meshing with the size of every patch.
"""

import gzip
import json
from pathlib import Path

import numpy as np

from simulation.case.slice_layers import SECTION, slice_layers
from simulation.case.write_case import CasePlan

MESH_FILE = "mesh.json.gz"

# Cell kinds, in the order the page's legend lists them. A cell in several zones
# shows the last that applies: a fan disc over a person zone shows as fan.
REMOVED, AIR, PEOPLE, LIGHTS, EQUIPMENT, FAN_MOTOR, WALL, FAN = range(8)
KIND_NAMES = [
    "removed",
    "air",
    "people",
    "lights",
    "equipment",
    "fan motor",
    "external wall",
    "fan",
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
    heat_kinds = [_HEAT_KINDS[h.kind] for h in plan.loads.heat]
    heat_kinds += [WALL] * len(plan.loads.walls)
    for zone, kind in zip(plan.selection.heat, heat_kinds, strict=True):
        kinds[zone.labels] = kind
    for zone in plan.selection.fans:
        kinds[zone.labels] = FAN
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
    heat_kinds = [h.kind for h in plan.loads.heat] + ["wall"] * len(plan.loads.walls)
    heat_names = [h.name for h in plan.loads.heat] + [
        f"External wall {w.edge}" for w in plan.loads.walls
    ]
    preview = {
        "grid": {
            "origin": list(grid.origin),
            "spacing": list(grid.spacing),
            "counts": list(grid.counts),
            "cells": grid.cell_count,
        },
        "kinds": KIND_NAMES,
        "layers": layers,
        "section_y": section_y,
        "air_cells": len(plan.selection.fluid),
        "removed_cells": grid.cell_count - len(plan.selection.fluid),
        "sources": [
            {
                "name": name,
                "kind": kind,
                "watts": round(zone.watts, 1),
                "cells": len(zone.labels),
            }
            for zone, kind, name in zip(
                plan.selection.heat, heat_kinds, heat_names, strict=True
            )
        ],
        "fans": [
            {
                "name": fan.name,
                "cells": len(zone.labels),
                "speed_m_s": round(float(np.linalg.norm(zone.velocity)), 2),
            }
            for zone, fan in zip(plan.selection.fans, plan.loads.fans, strict=True)
        ],
        "patches": patch_faces,
        "estimate_c": round(plan.zone.room_c, 2),
        "max_iterations": plan.max_iterations,
    }
    with gzip.open(run_dir / MESH_FILE, "wt") as file:
        json.dump(preview, file, separators=(",", ":"))
