import numpy as np
import pytest

from simulation.case.mesh_grid import MeshGrid
from simulation.case.people_zones import body_boxes, people_cells
from simulation.case.write_case import plan_case, write_system
from simulation.loads import PeopleLoad
from simulation.room import Room


def group(**update) -> PeopleLoad:
    base = {
        "name": "Desks",
        "centre": (2.0, 1.5, 0.6),
        "size": (2.0, 1.0, 1.2),
        "people": 4,
        "co2_m3_s": 0.0,
        "moisture_kg_s": 0.0,
        "model": "bodies",
        "posture": "seated",
    }
    return PeopleLoad(**(base | update))


def uniform_grid(step: float) -> MeshGrid:
    def axis(top):
        return tuple(float(v) for v in np.arange(0, top + 1e-9, step))

    return MeshGrid(axis(4.0), axis(3.0), axis(2.5))


def test_bodies_in_a_regular_pattern_inside_the_box():
    boxes = body_boxes(group())
    assert len(boxes) == 4
    for low, high in boxes:
        assert min(low[:2]) >= 1.0
        assert high[0] <= 3.0
        assert high[1] <= 2.0
        assert low[2] == 0
        assert high[2] == pytest.approx(1.2)


def test_layout_places_each_body():
    boxes = body_boxes(group(layout=((1.2, 1.5), (2.8, 1.5)), people=2))
    centres = [((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2) for lo, hi in boxes]
    assert centres == [pytest.approx((1.2, 1.5)), pytest.approx((2.8, 1.5))]


def test_bodies_are_removed_and_heat_goes_around_them():
    grid = uniform_grid(0.1)
    centres = grid.centres()
    fluid = np.ones(len(centres), dtype=bool)
    cells = people_cells([group()], grid, centres, fluid)
    assert cells.solids.sum() == 4 * 4 * 4 * 12  # 0.4 x 0.4 x 1.2 m in 0.1 m cells
    heat = cells.heat_masks["Desks"]
    assert heat.any()
    assert not (heat & cells.solids).any()
    assert not cells.warnings


def test_bodies_on_coarse_cells_fall_back_to_a_box():
    grid = uniform_grid(0.25)
    centres = grid.centres()
    cells = people_cells([group()], grid, centres, np.ones(len(centres), dtype=bool))
    assert not cells.solids.any()
    assert "Desks" not in cells.heat_masks
    assert "modelled as a box" in cells.warnings[0]


def test_crowd_spreads_heat_to_head_height_with_optional_drag():
    grid = uniform_grid(0.1)
    centres = grid.centres()
    crowd = group(model="crowd", posture="standing", crowd_drag=True, people=3.0)
    cells = people_cells([crowd], grid, centres, np.ones(len(centres), dtype=bool))
    heat = centres[cells.heat_masks["Desks"]]
    assert heat[:, 2].max() < 1.7
    assert heat[:, 2].min() < 0.1
    (zone,) = cells.porosity
    # f = C_D a, a = people x 0.6 m² / (area x height)
    assert zone.forchheimer_1_m == pytest.approx(1.1 * 3 * 0.6 / (2.0 * 1.0 * 1.7))


def test_case_has_a_porosity_source_for_a_dragging_crowd(tmp_path, box_room):
    crowd = {
        "name": "Queue",
        "model": "crowd",
        "posture": "standing",
        "crowd_drag": True,
        "density_per_m2": 1.5,
        "centre": [2, 1.5, 0.85],
        "size": [2, 2, 1.7],
        "count": 0,
    }
    room = Room.model_validate({**box_room.model_dump(), "people": [crowd]})
    plan = plan_case(tmp_path, room, room.default_scenario(), "coarse")
    write_system(plan, cores=2)
    options = (tmp_path / "constant/fvOptions").read_text()
    assert "type explicitPorositySource;" in options
    assert "type DarcyForchheimer;" in options
