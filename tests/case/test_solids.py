import numpy as np
import pytest

from simulation.case.mesh_grid import grid_for_room
from simulation.case.select_cells import select_cells
from simulation.case.solids import floor_height, occupied_cells, solid_cells
from simulation.loads import resolve_loads
from simulation.room import Obstacle, Room

SQUARE = [(0, 0), (4, 0), (4, 4), (0, 4)]


def _two_storeys(box_room: Room) -> Room:
    data = box_room.model_dump() | {
        "height_m": 6.0,
        "levels": [
            {
                "name": "Level 1",
                "z_m": 3.0,
                "thickness_m": 0.3,
                "voids": [[[2.5, 0.5], [3.5, 0.5], [3.5, 2.5], [2.5, 2.5]]],
            }
        ],
    }
    return Room.model_validate(data)


def test_polygon_with_a_hole_is_solid_only_outside_the_hole():
    ring = Obstacle(
        name="Ring",
        polygon=SQUARE,
        holes=[[(1, 1), (3, 1), (3, 3), (1, 3)]],
        z_m=(0, 1),
    )
    assert ring.bounds() == ((0, 0, 0), (4, 4, 1))
    points = np.array([[0.5, 0.5, 0.5], [2, 2, 0.5], [0.5, 0.5, 1.5]])
    assert solid_cells(ring, points).tolist() == [True, False, False]


def test_polygon_obstacle_needs_heights():
    with pytest.raises(ValueError, match="z_m"):
        Obstacle(name="Column", polygon=SQUARE)


def test_slab_is_solid_except_its_void(box_room):
    room = _two_storeys(box_room)
    grid = grid_for_room(room, "coarse")
    # The slab's faces are grid lines, so it is a whole number of cells thick.
    assert np.isclose(grid.lines(2), 2.7).any()
    assert np.isclose(grid.lines(2), 3.0).any()
    selection = select_cells(room, resolve_loads(room, room.default_scenario()), grid)
    air = grid.centres()[selection.fluid]
    in_slab = (air[:, 2] > 2.7) & (air[:, 2] < 3.0)
    assert in_slab.any()
    assert np.all((air[in_slab, 0] > 2.5) & (air[in_slab, 0] < 3.5))


def test_occupied_zone_is_measured_from_each_floor(box_room):
    room = _two_storeys(box_room)
    points = np.array(
        [
            [1, 1, 1.0],  # ground floor
            [1, 1, 2.5],  # under the slab: above the ground floor's zone
            [1, 1, 4.0],  # on level 1
            [3, 1.5, 4.0],  # over the void: 4 m above the ground
            [1, 1, 5.5],  # above level 1's zone
        ]
    )
    assert floor_height(room, points).tolist() == [0, 0, 3, 0, 3]
    assert occupied_cells(room, points).tolist() == [True, False, True, False, False]


def test_walkable_tier_raises_the_occupied_zone(box_room):
    tier = {
        "name": "Tier",
        "centre": [2, 1.5, 0.5],
        "size": [4, 3, 1],
        "walkable": True,
    }
    room = Room.model_validate(box_room.model_dump() | {"obstacles": [tier]})
    points = np.array([[2, 1.5, 1.05], [2, 1.5, 2.3]])
    assert occupied_cells(room, points).tolist() == [False, True]


def test_level_needs_air_above_it(box_room):
    with pytest.raises(ValueError, match="2 m of air"):
        Room.model_validate(
            box_room.model_dump() | {"levels": [{"name": "Mezz", "z_m": 1.0}]}
        )
