import pytest

from simulation.room import Room, on_or_inside, point_in_polygon

L_SHAPE = [(0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4)]


def _with(room: Room, **changes) -> dict:
    return room.model_dump() | changes


def test_point_in_polygon_l_shape():
    assert point_in_polygon(1, 3, L_SHAPE)
    assert not point_in_polygon(3, 3, L_SHAPE)


def test_on_or_inside_accepts_the_outline():
    assert on_or_inside(4, 1, L_SHAPE)
    assert not on_or_inside(4.5, 1, L_SHAPE)


def test_default_scenario_totals(box_room):
    scenario = box_room.default_scenario()
    assert scenario.supply_flow_m3_h == 360
    assert scenario.fans_on == 1
    assert scenario.people == 4
    assert scenario.lights_w == 100
    assert scenario.equipment_w == 60


def test_area_and_perimeter(box_room):
    assert box_room.floor_area_m2() == 12
    assert box_room.perimeter_m() == 14
    assert box_room.edge_length_m(1) == 3


def test_rejects_self_crossing_footprint(box_room):
    with pytest.raises(ValueError, match="crosses itself"):
        Room.model_validate(_with(box_room, footprint=[[0, 0], [4, 3], [4, 0], [0, 3]]))


def test_rejects_object_outside_footprint(box_room):
    supplies = [box_room.supplies[0].model_dump() | {"centre": (9, 1, 2.5)}]
    with pytest.raises(ValueError, match="outside the footprint"):
        Room.model_validate(_with(box_room, supplies=supplies))


def test_rejects_object_above_ceiling(box_room):
    fans = [box_room.fans[0].model_dump() | {"centre": (2, 1.5, 3.0)}]
    with pytest.raises(ValueError, match="height"):
        Room.model_validate(_with(box_room, fans=fans))


def test_rejects_missing_return(box_room):
    with pytest.raises(ValueError, match="returns"):
        Room.model_validate(_with(box_room, returns=[]))


def test_rejects_unknown_wall_edge(box_room):
    with pytest.raises(ValueError, match="edge 7"):
        Room.model_validate(_with(box_room, external_walls=[{"edge": 7}]))
