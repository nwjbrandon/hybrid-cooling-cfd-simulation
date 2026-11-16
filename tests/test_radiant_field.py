import math

import numpy as np
import pytest

from simulation.radiant_field import (
    Surface,
    mean_radiant_c,
    plane_radiant_c,
    projected_solid_angle,
    radiant_asymmetry,
    solid_angles,
    triangulate,
)


def _box_surfaces(w=4.0, d=3.0, h=2.5, temps=None):
    temps = temps or {}
    faces = {
        "floor": [(0, 0, 0), (w, 0, 0), (w, d, 0), (0, d, 0)],
        "ceiling": [(0, 0, h), (0, d, h), (w, d, h), (w, 0, h)],
        "south": [(0, 0, 0), (0, 0, h), (w, 0, h), (w, 0, 0)],
        "north": [(0, d, 0), (w, d, 0), (w, d, h), (0, d, h)],
        "west": [(0, 0, 0), (0, d, 0), (0, d, h), (0, 0, h)],
        "east": [(w, 0, 0), (w, 0, h), (w, d, h), (w, d, 0)],
    }
    return [Surface(n, triangulate(p), temps.get(n, 24.0)) for n, p in faces.items()]


def test_solid_angles_of_a_closed_box_add_to_4_pi():
    surfaces = _box_surfaces()
    points = np.array([[1, 1, 1], [3.9, 0.2, 2.4], [2, 1.5, 1.25]])
    total = sum(solid_angles(points, s.triangles).sum(axis=1) for s in surfaces)
    assert total == pytest.approx(np.full(3, 4 * math.pi), rel=1e-9)


def test_uniform_surfaces_give_their_temperature():
    points = np.array([[1, 1, 1.1], [3, 2, 0.6]])
    assert mean_radiant_c(points, _box_surfaces()) == pytest.approx([24, 24])


def test_warm_window_raises_mrt_near_it():
    surfaces = _box_surfaces(temps={"west": 32.0})
    near, far = mean_radiant_c(np.array([[0.5, 1.5, 1.1], [3.5, 1.5, 1.1]]), surfaces)
    assert near > far > 24
    assert near - far > 1


def test_projected_solid_angle_of_a_half_space_is_pi():
    # The floor of a huge room, seen from just above it, fills the downward hemisphere.
    floor = triangulate(
        [(-1e4, -1e4, 0), (1e4, -1e4, 0), (1e4, 1e4, 0), (-1e4, 1e4, 0)]
    )
    point = np.array([0.0, 0.0, 1.0])
    phi = sum(projected_solid_angle(point, t, np.array([0, 0, -1.0])) for t in floor)
    assert phi == pytest.approx(math.pi, rel=1e-3)


def test_plane_radiant_and_asymmetry():
    surfaces = _box_surfaces(temps={"ceiling": 34.0})
    point = np.array([2.0, 1.5, 1.1])
    up = plane_radiant_c(point, np.array([0, 0, 1.0]), surfaces)
    down = plane_radiant_c(point, np.array([0, 0, -1.0]), surfaces)
    assert up > down
    asymmetry = radiant_asymmetry(point, surfaces)
    assert asymmetry["vertical_k"] == pytest.approx(up - down)
    assert asymmetry["horizontal_k"] == pytest.approx(0, abs=1e-6)  # symmetric in plan


def test_triangulates_an_l_shape():
    l_shape = [(0, 0, 0), (4, 0, 0), (4, 2, 0), (2, 2, 0), (2, 4, 0), (0, 4, 0)]
    triangles = triangulate(l_shape)
    area = sum(
        np.linalg.norm(np.cross(t[1] - t[0], t[2] - t[0])) / 2 for t in triangles
    )
    assert area == pytest.approx(12)
