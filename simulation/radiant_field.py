"""Mean radiant temperature and plane radiant temperature at every point (part 06).

One room-wide radiant temperature hides warm windows and sunlit floors
[Awbi92]. Here each point sees the room's surfaces, each at its own
temperature:

- **Mean radiant temperature** as seen by a small sphere: each surface's angle
  factor is its solid angle over 4 pi (exact, for triangles by Van Oosterom and
  Strackee's formula), and T_r^4 = sum F_i T_i^4 in kelvin. ISO 7726's
  angle factors for a seated or standing person (Table C.1) would weight
  surfaces by a body's shape; their constants were recalled in research, not
  checked, so the sphere is used until the standard is to hand.
- **Plane radiant temperature** for one side of a small flat surface: the
  angle factors are projected solid angles over pi (Lambert's contour formula),
  clipped to the half-space the plane faces. Radiant asymmetry is the
  difference between opposite sides [ISO 7730].

Surfaces are triangles; polygons (an L-shaped floor) are fan- or ear-triangulated.
"""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

KELVIN = 273.15


@dataclass(frozen=True)
class Surface:
    """A flat surface at one temperature, as triangles (n, 3, 3)."""

    name: str
    triangles: NDArray[np.float64]
    temperature_c: float


def triangulate(polygon: list[tuple[float, float, float]]) -> NDArray[np.float64]:
    """Return a simple planar polygon as triangles, by ear clipping."""
    points = np.asarray(polygon, dtype=float)
    normal = np.zeros(3)
    for i in range(len(points)):
        normal += np.cross(points[i], points[(i + 1) % len(points)])
    normal /= np.linalg.norm(normal) or 1.0
    remaining = list(range(len(points)))
    triangles = []
    guard = 0
    while len(remaining) > 3 and guard < 10_000:
        guard += 1
        for k in range(len(remaining)):
            a, b, c = (remaining[(k + d) % len(remaining)] for d in (-1, 0, 1))
            pa, pb, pc = points[a], points[b], points[c]
            if np.cross(pb - pa, pc - pb) @ normal <= 1e-12:
                continue
            others = [points[i] for i in remaining if i not in (a, b, c)]
            if any(_inside_triangle(p, pa, pb, pc, normal) for p in others):
                continue
            triangles.append((pa, pb, pc))
            remaining.pop(k)
            break
    triangles.append(tuple(points[i] for i in remaining))
    return np.asarray(triangles, dtype=float)


def _inside_triangle(p, a, b, c, normal) -> bool:
    return all(
        np.cross(v1 - v0, p - v0) @ normal >= -1e-12
        for v0, v1 in ((a, b), (b, c), (c, a))
    )


def solid_angles(
    points: NDArray[np.float64], triangles: NDArray[np.float64]
) -> NDArray:
    """Return each triangle's solid angle from each point: (points, triangles).

    Van Oosterom and Strackee (1983): tan(omega / 2) = |a . (b x c)| /
    (abc + (a.b)c + (a.c)b + (b.c)a), with a, b, c the vectors to the corners.
    """
    a = triangles[None, :, 0, :] - points[:, None, :]
    b = triangles[None, :, 1, :] - points[:, None, :]
    c = triangles[None, :, 2, :] - points[:, None, :]
    la, lb, lc = (np.linalg.norm(v, axis=2) for v in (a, b, c))
    triple = np.abs(np.einsum("ptk,ptk->pt", a, np.cross(b, c)))
    denominator = (
        la * lb * lc
        + np.einsum("ptk,ptk->pt", a, b) * lc
        + np.einsum("ptk,ptk->pt", a, c) * lb
        + np.einsum("ptk,ptk->pt", b, c) * la
    )
    return 2 * np.arctan2(triple, denominator)


def mean_radiant_c(points: NDArray[np.float64], surfaces: list[Surface]) -> NDArray:
    """Return the mean radiant temperature at each point (a small sphere's view)."""
    weighted = np.zeros(len(points))
    total = np.zeros(len(points))
    for surface in surfaces:
        omega = solid_angles(points, surface.triangles).sum(axis=1)
        weighted += omega * (surface.temperature_c + KELVIN) ** 4
        total += omega
    # The surfaces close the room, so the solid angles add to 4 pi; dividing by
    # their sum keeps a point in a gap (a staircase step) consistent.
    return (weighted / np.maximum(total, 1e-12)) ** 0.25 - KELVIN


def clip(triangle: NDArray, origin: NDArray, normal: NDArray) -> list[NDArray]:
    """Return the parts of a triangle in front of a plane, as triangles."""
    side = (triangle - origin) @ normal
    kept: list[NDArray] = []
    for i in range(3):
        p, q = triangle[i], triangle[(i + 1) % 3]
        sp, sq = side[i], side[(i + 1) % 3]
        if sp >= 0:
            kept.append(p)
        if (sp >= 0) != (sq >= 0):
            kept.append(p + (q - p) * (sp / (sp - sq)))
    if len(kept) < 3:
        return []
    return [np.array([kept[0], kept[k], kept[k + 1]]) for k in range(1, len(kept) - 1)]


def projected_solid_angle(point: NDArray, triangle: NDArray, normal: NDArray) -> float:
    """Return a triangle's solid angle projected onto a plane (Lambert's formula).

    Phi = 1/2 |sum over edges of gamma_e (n . u_e)|, gamma_e the angle the edge
    subtends and u_e the unit normal of the plane through the point and the edge.
    """
    vectors = triangle - point
    lengths = np.linalg.norm(vectors, axis=1)
    if (lengths < 1e-9).any():
        return 0.0
    units = vectors / lengths[:, None]
    total = 0.0
    for i in range(3):
        a, b = units[i], units[(i + 1) % 3]
        cross = np.cross(a, b)
        size = np.linalg.norm(cross)
        if size < 1e-12:
            continue
        gamma = np.arctan2(size, a @ b)
        total += gamma * (cross / size) @ normal
    return abs(total) / 2


def plane_radiant_c(point: NDArray, normal: NDArray, surfaces: list[Surface]) -> float:
    """Return the plane radiant temperature on the side of a plane facing `normal`."""
    weighted = 0.0
    total = 0.0
    for surface in surfaces:
        for triangle in surface.triangles:
            for part in clip(triangle, point, normal):
                phi = projected_solid_angle(point, part, normal)
                weighted += phi * (surface.temperature_c + KELVIN) ** 4
                total += phi
    if total <= 0:
        return float("nan")
    return (weighted / total) ** 0.25 - KELVIN


def radiant_asymmetry(point: NDArray, surfaces: list[Surface]) -> dict[str, float]:
    """Return the vertical and horizontal radiant asymmetry at a point (K).

    Vertical: plane radiant temperature facing up minus facing down (warm
    ceiling positive). Horizontal: the largest difference between opposite
    sides along x or y.
    """
    axes = np.eye(3)
    up = plane_radiant_c(point, axes[2], surfaces)
    down = plane_radiant_c(point, -axes[2], surfaces)
    horizontal = max(
        abs(
            plane_radiant_c(point, axes[k], surfaces)
            - plane_radiant_c(point, -axes[k], surfaces)
        )
        for k in (0, 1)
    )
    return {"vertical_k": up - down, "horizontal_k": horizontal}
