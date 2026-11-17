"""People as bodies cut out of the mesh, and crowds with optional drag (part 05).

- **P1 `box`**: the group's box carries the convective heat (unchanged).
- **P2 `bodies`**: each person is a block removed from the mesh, seated
  0.4 x 0.4 x 1.2 m or standing 0.4 x 0.3 x 1.7 m; the convective heat goes
  into the one-cell layer of air around the blocks. A heated block predicts the
  main flow around a person [Brohus96]. A body under two cells across can't be
  resolved, so the group falls back to P1 with a warning.
- **Crowd**: heat spread over the box's floor area from 0 to 1.2 m (seated) or
  1.7 m (standing). With `crowd_drag`, a Darcy-Forchheimer drag on horizontal
  flow, f = C_D a with a the frontal area per unit volume: a plant-canopy
  analogy, not validated (no crowd-porosity paper was found).
"""

import math
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from simulation.case.mesh_grid import MeshGrid, inside_box
from simulation.loads import PeopleLoad
from simulation.room import BODY_SIZE_M

CROWD_HEIGHT_M = {"seated": 1.2, "standing": 1.7}
DRAG_COEFFICIENT = 1.1
"""C_D of a standing person, 1 to 1.2 (part 05)."""
FRONTAL_AREA_M2 = 0.6
"""Frontal area per person, 0.5 to 0.7 m² (part 05)."""
MIN_CELLS_ACROSS = 2


@dataclass(frozen=True)
class PorosityZone:
    """Cells where a crowd drags on the air: f (1/m) on horizontal flow."""

    name: str
    labels: NDArray[np.int64]
    forchheimer_1_m: float


@dataclass
class PeopleCells:
    """What people do to the mesh: solid bodies, heat cells, drag zones."""

    solids: NDArray[np.bool_]
    heat_masks: dict[str, NDArray[np.bool_]] = field(default_factory=dict)
    """Per group name, the cells that take its convective heat (bodies, crowds)."""
    porosity: list[PorosityZone] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    bodies: list[tuple[tuple, tuple]] = field(default_factory=list)


def body_boxes(group: PeopleLoad) -> list[tuple[tuple, tuple]]:
    """Return each person's block: at `layout`, or a regular pattern in the box."""
    count = max(round(group.people), 0)
    if not count:
        return []
    width, depth, height = BODY_SIZE_M[group.posture]
    if group.layout:
        spots = list(group.layout)[:count]
    else:
        sx, sy = group.size[0], group.size[1]
        columns = max(1, math.ceil(math.sqrt(count * sx / max(sy, 1e-6))))
        rows = math.ceil(count / columns)
        x0 = group.centre[0] - sx / 2
        y0 = group.centre[1] - sy / 2
        spots = [
            (x0 + (c + 0.5) * sx / columns, y0 + (r + 0.5) * sy / rows)
            for r in range(rows)
            for c in range(columns)
        ][:count]
    return [
        ((x - width / 2, y - depth / 2, 0.0), (x + width / 2, y + depth / 2, height))
        for x, y in spots
    ]


def people_cells(
    people: list[PeopleLoad],
    grid: MeshGrid,
    centres: NDArray[np.float64],
    fluid: NDArray[np.bool_],
) -> PeopleCells:
    """Return the body cells to remove, and the heat and drag cells per group."""
    result = PeopleCells(solids=np.zeros(len(centres), dtype=bool))
    for index, group in enumerate(people):
        if group.model == "bodies":
            boxes = body_boxes(group)
            local = min(grid.local_size(a, group.centre[a]) for a in range(2))
            width = min(BODY_SIZE_M[group.posture][:2])
            if width < MIN_CELLS_ACROSS * local:
                result.warnings.append(
                    f"{group.name}: bodies {width:.2f} m across need cells under "
                    f"{width / MIN_CELLS_ACROSS:.2f} m (here {local:.2f} m); "
                    "modelled as a box (P1)"
                )
                continue
            solid = np.zeros(len(centres), dtype=bool)
            for low, high in boxes:
                solid |= inside_box(centres, low, high)
            shell = np.zeros(len(centres), dtype=bool)
            for low, high in boxes:
                grown_low = tuple(
                    v - 1.01 * grid.local_size(a, v) for a, v in enumerate(low)
                )
                grown_high = tuple(
                    v + 1.01 * grid.local_size(a, v) for a, v in enumerate(high)
                )
                shell |= inside_box(centres, grown_low, grown_high)
            result.solids |= solid & fluid
            result.heat_masks[group.name] = shell & fluid & ~solid
            result.bodies.extend(boxes)
        elif group.model == "crowd":
            height = CROWD_HEIGHT_M[group.posture]
            low = (
                group.centre[0] - group.size[0] / 2,
                group.centre[1] - group.size[1] / 2,
                0.0,
            )
            high = (
                group.centre[0] + group.size[0] / 2,
                group.centre[1] + group.size[1] / 2,
                height,
            )
            mask = inside_box(centres, low, high) & fluid
            result.heat_masks[group.name] = mask
            if group.crowd_drag and mask.any():
                area = group.size[0] * group.size[1]
                frontal_density = group.people * FRONTAL_AREA_M2 / (area * height)
                result.porosity.append(
                    PorosityZone(
                        name=f"crowd_{index}",
                        labels=np.flatnonzero(mask),
                        forchheimer_1_m=DRAG_COEFFICIENT * frontal_density,
                    )
                )
    return result
