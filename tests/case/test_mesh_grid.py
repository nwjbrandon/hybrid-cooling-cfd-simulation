import numpy as np
import pytest

from simulation.case.mesh_grid import (
    MeshGrid,
    grid_for_room,
    inside_box,
    inside_disc,
    inside_polygon,
    near_segment,
)


def test_grid_for_room_sizes(box_room):
    grid = grid_for_room(box_room, "coarse")
    assert grid.counts == (16, 12, 10)
    assert grid.spacing == pytest.approx((0.25, 0.25, 0.25))
    assert grid.cell_count == 1920
    assert grid.corner() == pytest.approx((4, 3, 2.5))


def test_centres_follow_blockmesh_order():
    grid = MeshGrid(origin=(0, 0, 0), counts=(2, 3, 2), spacing=(1, 1, 1))
    centres = grid.centres()
    assert centres[0] == pytest.approx((0.5, 0.5, 0.5))
    assert centres[1] == pytest.approx((1.5, 0.5, 0.5))
    assert centres[2] == pytest.approx((0.5, 1.5, 0.5))
    assert centres[6] == pytest.approx((0.5, 0.5, 1.5))


def test_indices_round_trip():
    grid = MeshGrid(origin=(1, 2, 0), counts=(4, 3, 2), spacing=(0.5, 0.5, 1))
    index = grid.indices(grid.centres())
    labels = index[:, 0] + 4 * (index[:, 1] + 3 * index[:, 2])
    assert (labels == np.arange(24)).all()


def test_shapes():
    points = np.array([[1, 3, 0], [3, 3, 0], [0.5, 0.5, 1.0]], dtype=float)
    l_shape = [(0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4)]
    assert inside_polygon(points, l_shape).tolist() == [True, False, True]
    assert inside_box(points, (0, 0, 0), (2, 4, 0.5)).tolist() == [True, False, False]
    assert near_segment(points, (0, 3), (4, 3), 0.1).tolist() == [True, True, False]
    disc = inside_disc(points, (0.5, 0.5, 1.1), (0, 0, -1), 0.3, 0.4)
    assert disc.tolist() == [False, False, True]
