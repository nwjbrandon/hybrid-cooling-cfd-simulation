import math

import numpy as np
import pytest

from simulation.case.write_case import plan_case, write_fields, write_system
from simulation.energy_balance import zone_energy_balance
from simulation.loads import resolve_loads, return_flows
from simulation.openings import (
    buoyancy_exchange_m3_s,
    door_cycle_m3,
    opening_geometry,
    pressure_flow_m3_s,
    stack_pressure_pa,
)
from simulation.room import Room

DOOR = {"name": "Door", "centre": [1.5, 0, 1.0], "size": [0.9, 0, 2.0]}


@pytest.fixture
def door_room(box_room) -> Room:
    return Room.model_validate(
        {**box_room.model_dump(), "fans": [], "openings": [DOOR], "outdoor_c": 30}
    )


def test_buoyancy_exchange_by_hand():
    # g' = 9.81 x 3.5 / 301.4 = 0.1139; Q = 0.6 / 3 x 0.9 x sqrt(0.1139 x 8)
    assert buoyancy_exchange_m3_s(0.9, 2.0, 26.5, 30.0) == pytest.approx(0.1718, 1e-3)
    assert buoyancy_exchange_m3_s(0.9, 2.0, 30.0, 26.5) == pytest.approx(0.1718, 1e-3)
    assert buoyancy_exchange_m3_s(0.9, 2.0, 25.0, 25.0) == 0


def test_pressure_flow_and_stack_pressure():
    assert pressure_flow_m3_s(1.0, 2.4) == pytest.approx(0.6 * 2.0)
    # Part 05: about 5.6 Pa over 18 m at 8 K
    assert stack_pressure_pa(18, 24, 32) == pytest.approx(5.6, abs=0.1)


def test_door_cycle_hinged_pumps_more_than_sliding():
    hinged = door_cycle_m3(1.0, 2.1, 24, 32, open_s=10)
    sliding = door_cycle_m3(1.0, 2.1, 24, 32, open_s=10, kind="door_sliding")
    k = 0.4 + 0.0045 * 8
    exchange = k / 3 * math.sqrt(9.81 * 2.1**3 * 8 / 301.15) * 10
    assert hinged == pytest.approx(exchange + 0.5 * math.pi / 4 * 2.1, 1e-6)
    assert sliding == pytest.approx(0.6 * exchange, 1e-6)


def test_door_gets_a_buffer_outside(door_room):
    (shape,) = opening_geometry(door_room)
    assert shape.opening.resolved_model() == "O2"
    assert shape.outward == (0.0, -1.0)
    assert shape.buffer_high[1] == 0.0
    assert shape.buffer_low[1] == pytest.approx(-3.0)  # 1.5 door heights
    assert shape.patch == "outside_0"


def test_open_side_is_a_boundary_on_the_opening(door_room):
    side = {**DOOR, "kind": "open_side"}
    room = Room.model_validate({**door_room.model_dump(), "openings": [side]})
    (shape,) = opening_geometry(room)
    assert shape.buffer_low is None
    assert shape.patch == "opening_0"


def test_closed_door_is_ignored(door_room):
    closed = {**DOOR, "state": "closed"}
    room = Room.model_validate({**door_room.model_dump(), "openings": [closed]})
    assert opening_geometry(room) == []
    assert return_flows(room, 0.1) == [None]


def test_returns_take_their_design_flow_with_a_door(door_room):
    assert return_flows(door_room, 0.1) == [0.1]


def test_buffer_cells_are_air_outside_the_footprint(tmp_path, door_room):
    plan = plan_case(tmp_path, door_room, door_room.default_scenario(), "coarse")
    assert plan.grid.origin[1] == pytest.approx(-3.0)
    for line in (1.05, 1.95):
        assert np.isclose(plan.grid.lines(0), line).any()  # door edges are lines
    assert np.isclose(plan.grid.lines(2), 2.0).any()
    outside = plan.grid.centres()[plan.selection.outside]
    assert len(outside)
    assert (outside[:, 1] < 0).all()
    assert set(plan.selection.outside) <= set(plan.selection.fluid)


def test_case_has_the_buffer_patch_baffle_and_door_monitors(tmp_path, door_room):
    plan = plan_case(tmp_path, door_room, door_room.default_scenario(), "coarse")
    write_system(plan, cores=2)
    topo = (tmp_path / "system/topoSetDict").read_text()
    assert "name outside_0;" in topo
    assert "source setAndNormalToFaceZone;" in topo
    assert "name door_0;" in topo
    baffles = (tmp_path / "system/createBafflesDict").read_text()
    assert "zoneName baffle_0;" in baffles
    assert "outside_0" in (tmp_path / "system/createPatchDict").read_text()
    control = (tmp_path / "system/controlDict").read_text()
    assert "regionType faceZone;" in control
    assert "operation weightedSum;" in control
    write_fields(plan, {"supply_0": 4, "return_0": 4, "outside_0": 100})
    velocity = (tmp_path / "0/U").read_text()
    assert "pressureInletOutletVelocity" in velocity
    assert "flowRateOutletVelocity" in velocity  # the return holds its design flow
    assert "totalPressure" in (tmp_path / "0/p_rgh").read_text()
    assert "baffle_.*" in velocity
    temperature = (tmp_path / "0/T").read_text()
    assert f"inletValue uniform {30 + 273.15:.4f};" in temperature


def test_estimate_adds_the_door_exchange(door_room):
    sealed = Room.model_validate({**door_room.model_dump(), "openings": []})
    open_door = zone_energy_balance(
        resolve_loads(door_room, door_room.default_scenario())
    )
    closed = zone_energy_balance(resolve_loads(sealed, sealed.default_scenario()))
    assert closed.infiltration_m3_s == 0
    assert open_door.room_c > closed.room_c
    expected = buoyancy_exchange_m3_s(0.9, 2.0, open_door.room_c, 30)
    assert open_door.infiltration_m3_s == pytest.approx(expected, 1e-3)
    assert open_door.infiltration_w == pytest.approx(
        1.2 * 1006 * expected * (30 - open_door.room_c), 1e-3
    )


def test_a_scenario_opens_a_door_by_name(door_room):
    closed = Room.model_validate(
        {**door_room.model_dump(), "openings": [{**DOOR, "state": "closed"}]}
    )
    scenario = closed.default_scenario().model_copy(
        update={"door_states": {"Door": "open"}}
    )
    assert resolve_loads(closed, closed.default_scenario()).openings == []
    assert [o.name for o in resolve_loads(closed, scenario).openings] == ["Door"]
    bad = scenario.model_copy(update={"door_states": {"Back door": "open"}})
    with pytest.raises(ValueError, match="Back door"):
        resolve_loads(closed, bad)


def test_holdroom_boarding_scenario_opens_the_aerobridge_door():
    from simulation.rooms import find_resolved

    resolved = find_resolved("gate-holdroom")
    boarding = resolved.find_scenario("boarding").scenario
    assert boarding.door_states == {"Aerobridge door": "open"}
    loads = resolve_loads(resolved.room, boarding)
    assert [o.name for o in loads.openings] == ["Aerobridge door"]
    assert zone_energy_balance(loads).infiltration_w > 0


def test_buffer_stops_a_little_above_the_door():
    from simulation.openings import buffer_top_m
    from simulation.room import Opening

    door = Opening(name="Door", centre=(5, 0, 1.5), size=(3, 0, 3))
    assert buffer_top_m(door, 8.0) == 5.0  # 3 m door: 2 m above it
    assert buffer_top_m(door, 4.0) == 4.0  # never above the room
    tall = Opening(name="Hangar", centre=(5, 0, 3), size=(8, 0, 6))
    assert buffer_top_m(tall, 20.0) == 9.0  # 1.5 door heights
