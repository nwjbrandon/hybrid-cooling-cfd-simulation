import pytest

from simulation.energy_balance import zone_energy_balance
from simulation.loads import resolve_loads


def test_matches_hand_balance(box_room):
    loads = resolve_loads(box_room, box_room.default_scenario())
    zone = zone_energy_balance(loads)
    removal = 1.2 * 1006 * 0.1
    expected = (removal * 15 + 16.5 * 33 + 500 + 200) / (removal + 16.5)
    assert zone.room_c == pytest.approx(expected)
    assert zone.capacity_w == pytest.approx(removal * 11)
    assert zone.envelope_w == pytest.approx(16.5 * (33 - expected) + 200)


def test_more_supply_is_cooler(box_room):
    base = box_room.default_scenario()
    more = base.model_copy(update={"supply_flow_m3_h": 720})
    warm = zone_energy_balance(resolve_loads(box_room, base)).room_c
    cool = zone_energy_balance(resolve_loads(box_room, more)).room_c
    assert cool < warm


def test_no_supply_and_no_envelope_raises(box_room):
    room = box_room.model_copy(update={"external_walls": []})
    scenario = room.default_scenario().model_copy(update={"supply_flow_m3_h": 0})
    with pytest.raises(ValueError, match="No supply air"):
        zone_energy_balance(resolve_loads(room, scenario))
