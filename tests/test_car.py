import numpy as np
import pytest

from simulation.case.mesh_grid import grid_for_room
from simulation.case.select_cells import body_cells, select_cells
from simulation.loads import moving_u, outside_h_w_m2k, resolve_loads
from simulation.room import BodyCut
from simulation.room_checks import check_room
from simulation.rooms import find_resolved


def car():
    resolved = find_resolved("small-car")
    return resolved.room, resolved.find_scenario("parked-sun").scenario


def test_body_cuts_make_the_dashboard_and_rakes_solid():
    cut = BodyCut(name="Wedge", plane="xz", polygon=[(0, 0), (1, 0), (0, 1)])
    centres = np.array([[0.2, 5.0, 0.2], [0.8, 5.0, 0.8], [0.2, 5.0, 0.2]])
    assert body_cells(cut, centres).tolist() == [True, False, True]
    narrow = cut.model_copy(update={"extent": (0, 1)})
    assert not body_cells(narrow, centres).any()  # y = 5 is outside its extent
    room, scenario = car()
    grid = grid_for_room(room, "fine")
    selection = select_cells(room, resolve_loads(room, scenario), grid)
    centres = grid.centres()
    air = np.zeros(len(centres), dtype=bool)
    air[selection.fluid] = True
    windscreen = (centres[:, 0] < 0.3) & (centres[:, 2] > 1.0)
    assert not (air & windscreen).any()
    footwell = (centres[:, 0] > 0.2) & (centres[:, 0] < 0.5) & (centres[:, 2] < 0.4)
    assert (air & footwell).any()


def test_the_car_template_checks_out():
    room, _ = car()
    assert room.kind == "car"
    assert room.height_m == 1.2
    # Only the face vents' spacing: they sit close on any dashboard.
    assert all("their jets will merge" in w.message for w in check_room(room))


def test_the_sun_through_the_glass_reaches_the_estimate_and_the_case():
    room, sun = car()
    shade = sun.model_copy(update={"sun_w_m2": 0})
    assert resolve_loads(room, sun).glazing_w > 300
    assert resolve_loads(room, shade).glazing_w == 0
    grid = grid_for_room(room, "fine")
    selection = select_cells(room, resolve_loads(room, sun), grid)
    traced = sum(
        s.watts for s in selection.surfaces if s.name.startswith(("glazing", "sun_on"))
    )
    assert 100 < traced <= resolve_loads(room, sun).glazing_w + 1e-6


def test_speed_raises_the_outside_coefficient():
    assert outside_h_w_m2k(0) == pytest.approx(5.7)
    assert outside_h_w_m2k(50) == pytest.approx(58.5, abs=0.1)
    assert moving_u(5.5, None) == 5.5
    assert moving_u(5.5, 0) < moving_u(5.5, 50) < 5.5 * 1.2
