import numpy as np

from simulation.case.mesh_grid import grid_for_room
from simulation.case.slice_layers import SECTION, layer_cells, slice_layers, to_grid


def test_layers_below_the_ceiling_then_the_section(box_room):
    grid = grid_for_room(box_room, "coarse")
    layers = slice_layers(grid, box_room)
    assert [layer.key for layer in layers] == ["0.6", "1.2", "1.8", SECTION]
    z, y = grid.lines(2), grid.lines(1)
    k = layers[0].layer
    assert z[k] <= 0.6 < z[k + 1]
    section = layers[-1]
    assert y[section.layer] <= 1.5 < y[section.layer + 1]  # the supply's y
    assert section.position == (y[section.layer] + y[section.layer + 1]) / 2
    nx, _, nz = grid.counts
    assert section.size == nx * nz


def test_pick_flattens_row_by_row(box_room):
    grid = grid_for_room(box_room, "coarse")
    plan_layer, section = (
        slice_layers(grid, box_room)[1],
        slice_layers(grid, box_room)[-1],
    )
    nx = grid.counts[0]
    index = np.array([[3, 2, plan_layer.layer], [3, section.layer, 7], [0, 0, 0]])
    mask, flat = plan_layer.pick(index)
    assert mask.tolist() == [True, False, False]
    assert flat.tolist() == [2 * nx + 3]
    assert section.pick(index)[1].tolist() == [7 * nx + 3]


def test_layer_cells_are_air_in_a_layer(box_room):
    grid = grid_for_room(box_room, "coarse")
    fluid = np.arange(grid.cell_count)
    cells = layer_cells(grid, box_room, fluid)
    nx, ny, nz = grid.counts
    # Three plan layers, plus the section, less the cells they share.
    assert len(cells) == 3 * nx * ny + nx * nz - 3 * nx
    assert (np.diff(cells) > 0).all()


def test_to_grid():
    assert to_grid(np.array([2, 0]), np.array([1.23456, np.nan]), 3, 2) == [
        None,
        None,
        1.23,
    ]
