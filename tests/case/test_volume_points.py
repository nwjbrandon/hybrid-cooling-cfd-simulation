import numpy as np

from simulation.case.mesh_grid import MeshGrid, grid_for_room
from simulation.case.volume_points import volume_sampling
from simulation.case.write_case import plan_case


def test_every_air_cell_below_the_limit(tmp_path, box_room):
    plan = plan_case(tmp_path, box_room, box_room.default_scenario(), "coarse")
    sampling = volume_sampling(plan.grid, plan.selection.fluid)
    assert sampling.stride == 1
    assert (sampling.labels == plan.selection.fluid).all()
    assert sampling.shape == plan.grid.counts
    dense = sampling.dense(np.ones(len(sampling.labels)))
    assert np.isfinite(dense).sum() == len(plan.selection.fluid)


def test_every_nth_cell_above_the_limit():
    grid = MeshGrid.uniform((0, 0, 0), (10, 10, 10), (0.1, 0.1, 0.1))
    fluid = np.arange(grid.cell_count)
    sampling = volume_sampling(grid, fluid, full_limit=200)
    assert sampling.stride == 2  # 1,000 cells; every 2nd per axis leaves 125
    assert len(sampling.labels) == 125
    assert sampling.shape == (5, 5, 5)
    assert sampling.x[-1] == 1.0
    centres = grid.centres()[sampling.labels]
    assert (np.round(centres[:, 0] / 0.1 - 0.5) % 2 == 0).all()


def test_no_points_in_obstacles(tmp_path, box_room):
    plan = plan_case(tmp_path, box_room, box_room.default_scenario(), "coarse")
    sampling = volume_sampling(plan.grid, plan.selection.fluid)
    centres = plan.grid.centres()[sampling.labels]
    in_table = (
        (np.abs(centres[:, 0] - 2) < 0.45)
        & (np.abs(centres[:, 1] - 1.5) < 0.45)
        & (centres[:, 2] < 0.75)
    )
    assert not in_table.any()


def test_office_coarse_records_every_cell():
    from simulation.rooms import find_room

    office = find_room("office-level-6")
    grid = grid_for_room(office, "coarse")
    sampling = volume_sampling(grid, np.arange(grid.cell_count))
    assert sampling.stride == 1
