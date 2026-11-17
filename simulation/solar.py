"""The sun's beam through a vehicle's glazing onto what it lands on (part 15, C100).

Glass brings 50-75 % of a car's heat gain and the sun lands on the occupants
directly. The direct beam is traced through each glazing panel: rays on a grid
over the panel carry the panel's share of the transmitted beam, `I tau cos(theta)
dA`, along the sun's direction through the structured grid until they reach
solid (a seat, the dashboard, the floor), a person, or leave the domain. The
power lands in the last air cell before the hit: the heated surface gives it to
the air beside it (the solver has no radiation; decision 15, option a); the
grid's edge is the floor, walls and roof, so a ray leaving it has hit one. A
panel the sun is behind lets nothing in. What lands on people is
counted per person, for the comfort of the seat in the sun.

Sun direction: azimuth 0 points the sun toward +y and 90 toward +x (the sun is
*in* that direction), altitude above the horizontal.
"""

import math
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from simulation.room import GlazingPanel

RAYS_PER_M = 40
STEP_SHARE = 0.25
"""Rays step a quarter of the smallest cell, so none jumps a thin solid."""


@dataclass
class SolarResult:
    """Where the transmitted beam went, W."""

    cells: dict[int, float] = field(default_factory=dict)
    """Power into each air cell (grid label) beside a surface it lit."""
    people: dict[str, float] = field(default_factory=dict)
    entered_w: float = 0.0
    lost_w: float = 0.0


def sun_direction(azimuth_deg: float, altitude_deg: float) -> NDArray[np.float64]:
    """Return the unit vector the beam travels along (from the sun, downward)."""
    az, alt = math.radians(azimuth_deg), math.radians(altitude_deg)
    toward_sun = np.array(
        [math.cos(alt) * math.sin(az), math.cos(alt) * math.cos(az), math.sin(alt)]
    )
    return -toward_sun


def transmitted_w(panel: GlazingPanel, direction: NDArray, irradiance: float) -> float:
    """Return the beam power through a panel, W: I tau |cos theta| A."""
    normal, area = panel.normal_and_area()
    return (
        irradiance * panel.transmittance * abs(float(np.dot(normal, direction))) * area
    )


def trace(
    panels: list[GlazingPanel],
    direction: NDArray[np.float64],
    irradiance: float,
    lines: tuple[NDArray, NDArray, NDArray],
    air: NDArray[np.bool_],
    people: dict[str, NDArray[np.bool_]] | None = None,
) -> SolarResult:
    """Trace the beam through every panel facing the sun.

    `lines` are the grid's x, y and z lines; `air` is a dense (nz, ny, nx) mask
    of air cells; `people` maps a name to a dense mask of that person's cells.
    """
    result = SolarResult()
    x, y, z = lines
    step = STEP_SHARE * min(np.diff(x).min(), np.diff(y).min(), np.diff(z).min())
    lo = np.array([x[0], y[0], z[0]])
    hi = np.array([x[-1], y[-1], z[-1]])
    nx, ny, nz = len(x) - 1, len(y) - 1, len(z) - 1
    people = people or {}
    # Glass on a staircased cut (a raked windscreen) sits up to a cell and a half
    # from the first air cell: the beam crosses that much solid before it enters.
    reach = 1.5 * max(np.diff(x).max(), np.diff(y).max(), np.diff(z).max())

    def cell(point: NDArray) -> tuple[int, int, int] | None:
        if np.any(point < lo) or np.any(point > hi):
            return None
        i = min(int(np.searchsorted(x, point[0], "right")) - 1, nx - 1)
        j = min(int(np.searchsorted(y, point[1], "right")) - 1, ny - 1)
        k = min(int(np.searchsorted(z, point[2], "right")) - 1, nz - 1)
        return k, j, i

    for panel in panels:
        power = transmitted_w(panel, direction, irradiance)
        if power <= 0:
            continue
        # Sun behind the panel: its beam doesn't enter.
        if (
            _entry(_bilinear(panel, 0.5, 0.5), direction, step, reach, cell, air)
            is None
        ):
            continue
        a, b, _, d = (np.asarray(c, dtype=float) for c in panel.corners)
        u_len = np.linalg.norm(b - a)
        v_len = np.linalg.norm(d - a)
        nu = max(2, int(u_len * RAYS_PER_M))
        nv = max(2, int(v_len * RAYS_PER_M))
        share = power / (nu * nv)
        result.entered_w += power
        for s in (np.arange(nu) + 0.5) / nu:
            for t in (np.arange(nv) + 0.5) / nv:
                point = _entry(
                    _bilinear(panel, s, t), direction, step, reach, cell, air
                )
                last = None
                if point is None:
                    result.lost_w += share
                    continue
                landed = False
                for _ in range(10_000):
                    here = cell(point)
                    hit = None
                    if here is not None:
                        hit = next((n for n, m in people.items() if m[here]), None)
                    if hit is not None:
                        result.people[hit] = result.people.get(hit, 0.0) + share
                        landed = True
                        break
                    # Solid, or the domain's floor, walls or ceiling: a surface.
                    if here is None or not air[here]:
                        if last is not None:
                            label = last[2] + nx * (last[1] + ny * last[0])
                            result.cells[label] = result.cells.get(label, 0.0) + share
                            landed = True
                        break
                    last = here
                    point = point + direction * step
                if not landed:
                    result.lost_w += share
    return result


def _entry(start, direction, step, reach, cell, air):
    """Return the first point in air along the beam from the glass, or None."""
    travelled = step
    while travelled <= reach:
        point = start + direction * travelled
        here = cell(point)
        if here is None:
            return None
        if air[here]:
            return point
        travelled += step
    return None


def _bilinear(panel: GlazingPanel, s: float, t: float) -> NDArray[np.float64]:
    a, b, c, d = (np.asarray(p, dtype=float) for p in panel.corners)
    return (1 - s) * (1 - t) * a + s * (1 - t) * b + s * t * c + (1 - s) * t * d
