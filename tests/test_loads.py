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


def test_systems_ducts_and_temperatures(box_room):
    from simulation.room import Room

    data = box_room.model_dump()
    second = data["supplies"][0] | {"name": "Supply B", "centre": [3, 1.5, 2.5]}
    data["supplies"].append(second | {"system": "AHU-2"})
    duct = {"from": "fan", "length_m": 3, "diameter_m": 0.2, "terminal": True}
    data["systems"] = [
        {"name": "AHU-1", "ducts": {"segments": [duct | {"to": "Supply"}]}},
        {
            "name": "AHU-2",
            "supply_c": 18,
            "ducts": {"segments": [duct | {"to": "Supply B"}]},
        },
    ]
    room = Room.model_validate(data)
    scenario = room.default_scenario().model_copy(update={"supply_c": 14})
    loads = resolve_loads(room, scenario)
    # The scenario moves every supply by the same amount: -1 K.
    assert [s.temperature_c for s in loads.supplies] == [14, 17]
    assert set(loads.ducts["systems"]) == {"AHU-1", "AHU-2"}
    assert loads.ducts["total_m3_h"] == pytest.approx(720, abs=0.5)
