import pytest

from simulation.loads import resolve_loads


def test_default_scenario_keeps_room_values(box_room):
    loads = resolve_loads(box_room, box_room.default_scenario())
    assert loads.supply_flow_m3_s() == pytest.approx(0.1)
    assert [f.flow_m3_s for f in loads.fans] == [pytest.approx(600 / 3600)]
    kinds = {h.kind: h.watts for h in loads.heat}
    assert kinds == {"people": 300, "lights": 100, "equipment": 60, "fan": 40}


def test_scenario_scales_totals(box_room):
    scenario = box_room.default_scenario().model_copy(
        update={"supply_flow_m3_h": 720, "people": 8, "lights_w": 0, "supply_c": 18}
    )
    loads = resolve_loads(box_room, scenario)
    assert loads.supply_flow_m3_s() == pytest.approx(0.2)
    assert loads.supplies[0].temperature_c == 18
    assert sum(h.watts for h in loads.heat if h.kind == "people") == 600
    assert not [h for h in loads.heat if h.kind == "lights"]


def test_fans_off_drops_fan_and_motor(box_room):
    scenario = box_room.default_scenario().model_copy(update={"fans_on": 0})
    loads = resolve_loads(box_room, scenario)
    assert loads.fans == []
    assert all(h.kind != "fan" for h in loads.heat)


def test_wall_conductance_and_envelope(box_room):
    loads = resolve_loads(box_room, box_room.default_scenario())
    wall = loads.walls[0]
    # 4 m x 2.5 m wall, half glass: 5 m² at 0.5 and 5 m² at 2.8 W/m²K.
    assert wall.conductance_w_k == pytest.approx(16.5)
    assert loads.envelope_w(23) == pytest.approx(16.5 * 10 + 200)
