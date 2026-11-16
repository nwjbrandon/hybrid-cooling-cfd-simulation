import numpy as np
import pytest

from simulation.case.mesh_grid import grid_for_room
from simulation.case.select_cells import select_cells
from simulation.loads import resolve_loads


def _select(room):
    loads = resolve_loads(room, room.default_scenario())
    grid = grid_for_room(room, "coarse")
    return grid, select_cells(room, loads, grid)


def test_obstacle_cells_are_not_air(box_room):
    grid, selection = _select(box_room)
    centres = grid.centres()[selection.fluid]
    in_table = (
        (np.abs(centres[:, 0] - 2) < 0.5)
        & (np.abs(centres[:, 1] - 1.5) < 0.5)
        & (centres[:, 2] < 0.8)
    )
    assert not in_table.any()
    # The table (1 x 1 x 0.8 m around (2, 1.5, 0.4)) removes the cells centred in it.
    all_centres = grid.centres()
    table = (
        (np.abs(all_centres[:, 0] - 2) <= 0.5)
        & (np.abs(all_centres[:, 1] - 1.5) <= 0.5)
        & (all_centres[:, 2] <= 0.8)
    )
    assert len(selection.fluid) == grid.cell_count - table.sum()


def test_every_source_has_air_cells(box_room):
    _, selection = _select(box_room)
    fluid = set(selection.fluid.tolist())
    assert [z.name for z in selection.envelope] == ["wall_0_opaque", "wall_0_glass"]
    for zone in [*selection.heat, *selection.envelope, *selection.surfaces]:
        assert len(zone.labels)
        assert set(zone.labels.tolist()) <= fluid


def test_small_source_grows_to_a_cell(box_room):
    _, selection = _select(box_room)
    laptop = next(z for z in selection.heat if z.watts == pytest.approx(60 * 0.8))
    assert len(laptop.labels) >= 1


def test_fixed_velocity_fan_carries_its_flow(box_room):
    _, selection = _select(box_room.model_copy(update={"fan_model": "fixed_velocity"}))
    fan = selection.fans[0]
    speed = -fan.velocity[2]
    assert speed * fan.cross_section_m2 == fan.flow_m3_s
