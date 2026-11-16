import numpy as np
import pytest

from simulation.case.mesh_grid import (
    PRESET_TARGETS,
    MeshGrid,
    grid_for_room,
    grid_payload,
    inside_box,
    inside_disc,
    inside_polygon,
    near_segment,
)


def test_graded_grid_for_a_room(box_room):
    grid = grid_for_room(box_room, "coarse")
    assert grid.origin == pytest.approx((0, 0, 0))
    assert grid.corner() == pytest.approx((4, 3, 2.5))
    targets = PRESET_TARGETS["coarse"]
    for axis in range(3):
        sizes = grid.sizes(axis)
        growth = np.maximum(sizes[1:] / sizes[:-1], sizes[:-1] / sizes[1:])
        assert growth.max() <= 1.25
        assert sizes.max() <= targets.elsewhere * 1.05
    # The supply at x = 1 is refined to the device target; far from it, coarser.
    assert grid.local_size(0, 1.0) == pytest.approx(targets.devices, rel=0.1)
    assert grid.local_size(2, 2.45) == pytest.approx(targets.devices, rel=0.1)
    assert grid.local_size(2, 1.0) > grid.local_size(2, 2.45)


def test_lines_fall_on_wall_corners():
    from simulation.room import Room

    room = Room.model_validate(
        {
            "id": "l",
            "name": "L",
            "footprint": [[0, 0], [6, 0], [6, 2.3], [3.7, 2.3], [3.7, 5], [0, 5]],
            "height_m": 2.7,
            "supplies": [
                {
                    "name": "S",
                    "centre": [1, 1, 2.7],
                    "size": [0.6, 0.6, 0],
                    "flow_m3_h": 300,
                }
            ],
            "returns": [{"name": "R", "centre": [5, 1, 2.7], "size": [0.6, 0.6, 0]}],
        }
    )
    grid = grid_for_room(room, "medium")
    assert np.min(np.abs(grid.lines(0) - 3.7)) < 1e-9
    assert np.min(np.abs(grid.lines(1) - 2.3)) < 1e-9


def test_presets_refine_in_order(box_room):
    counts = [
        grid_for_room(box_room, p).cell_count for p in ("coarse", "medium", "fine")
    ]
    assert counts[0] < counts[1] < counts[2]
    # Grid convergence needs each refinement step above 1.3 in cell size.
    assert (counts[1] / counts[0]) ** (1 / 3) > 1.3 or counts[1] / counts[
        0
    ] > 1.3**3 * 0.9


def test_uniform_grid_and_volumes():
    grid = MeshGrid.uniform((0, 0, 0), (2, 3, 2), (1, 1, 1))
    assert grid.is_uniform
    assert grid.spacing == pytest.approx((1, 1, 1))
    centres = grid.centres()
    assert centres[0] == pytest.approx((0.5, 0.5, 0.5))
    assert centres[1] == pytest.approx((1.5, 0.5, 0.5))
    assert centres[2] == pytest.approx((0.5, 1.5, 0.5))
    assert centres[6] == pytest.approx((0.5, 0.5, 1.5))
    assert grid.volumes().sum() == pytest.approx(12)


def test_indices_round_trip_on_a_graded_grid(box_room):
    grid = grid_for_room(box_room, "coarse")
    nx, ny, _ = grid.counts
    index = grid.indices(grid.centres())
    labels = index[:, 0] + nx * (index[:, 1] + ny * index[:, 2])
    assert (labels == np.arange(grid.cell_count)).all()
    assert grid.volumes().sum() == pytest.approx(4 * 3 * 2.5)
    sizes = grid.label_sizes(np.arange(grid.cell_count))
    assert np.prod(sizes, axis=1) == pytest.approx(grid.volumes())


def test_payload_has_lines(box_room):
    grid = grid_for_room(box_room, "coarse")
    payload = grid_payload(grid)
    assert len(payload["x"]) == grid.counts[0] + 1
    assert payload["counts"] == list(grid.counts)


def test_shapes():
    points = np.array([[1, 3, 0], [3, 3, 0], [0.5, 0.5, 1.0]], dtype=float)
    l_shape = [(0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4)]
    assert inside_polygon(points, l_shape).tolist() == [True, False, True]
    assert inside_box(points, (0, 0, 0), (2, 4, 0.5)).tolist() == [True, False, False]
    assert near_segment(points, (0, 3), (4, 3), 0.1).tolist() == [True, True, False]
    disc = inside_disc(points, (0.5, 0.5, 1.1), (0, 0, -1), 0.3, 0.4)
    assert disc.tolist() == [False, False, True]
