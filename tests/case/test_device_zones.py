import math

import numpy as np
import pytest

from simulation.case.device_zones import throw_constant
from simulation.case.write_case import plan_case
from simulation.constants import AIR_DENSITY_KG_M3
from simulation.room import Room


def _room(box_room: Room, **changes) -> Room:
    return Room.model_validate(box_room.model_dump() | changes)


def test_4way_momentum_matches_the_formula(tmp_path, box_room):
    plan = plan_case(tmp_path, box_room, box_room.default_scenario(), "coarse")
    jets = [z for z in plan.selection.devices.momentum if z.name.startswith("supply_0")]
    assert len(jets) == 4
    supply = plan.loads.supplies[0]
    q, a_k = supply.flow_m3_s, supply.effective_area_m2
    assert a_k == pytest.approx(0.15 * 0.5 * 0.5)
    horizontal = sum(math.hypot(z.force_n[0], z.force_n[1]) for z in jets)
    # Four sides each get rho (Q/4)(Q/A_k) cos(3 degrees) outward.
    expected = AIR_DENSITY_KG_M3 * q * (q / a_k) * math.cos(math.radians(3))
    assert horizontal == pytest.approx(expected, rel=1e-6)
    directions = {
        (round(np.sign(z.force_n[0])), round(np.sign(z.force_n[1]))) for z in jets
    }
    assert directions == {(1, 0), (-1, 0), (0, 1), (0, -1)}


def test_catalogue_area_changes_the_momentum(tmp_path, box_room):
    supply = box_room.supplies[0].model_dump() | {"effective_area_m2": 0.075}
    plan = plan_case(
        tmp_path,
        _room(box_room, supplies=[supply]),
        box_room.default_scenario(),
        "coarse",
    )
    assert not plan.loads.supplies[0].effective_area_typical
    assert not any("effective area" in w for w in plan.selection.devices.warnings)


def test_nozzle_uses_the_box_method(tmp_path, box_room):
    nozzle = {
        "name": "Nozzle",
        "centre": [0, 1.5, 2.0],
        "size": [0, 0.3, 0.3],
        "flow_m3_h": 360,
        "kind": "nozzle",
        "throw_m": 8,
    }
    room = _room(box_room, supplies=[nozzle])
    plan = plan_case(tmp_path, room, room.default_scenario(), "coarse")
    (box,) = plan.selection.devices.velocity
    assert box.velocity[0] > 0  # blows into the room, along +x
    supply = plan.loads.supplies[0]
    k = throw_constant(supply)
    assert k == pytest.approx(0.25 * 8 * math.sqrt(0.09) / 0.1)


def test_thrust_fan_sectors_add_up(tmp_path, box_room):
    fan = box_room.fans[0].model_dump() | {
        "kind": "ceiling",
        "diameter_m": 1.2,
        "speeds": [
            {"name": "low", "thrust_n": 0.5, "swirl_n": 0.1},
            {"name": "high", "thrust_n": 1.0, "swirl_n": 0.2},
        ],
    }
    room = _room(box_room, fans=[fan])
    plan = plan_case(tmp_path, room, room.default_scenario(), "coarse")
    sectors = [z for z in plan.selection.devices.momentum if z.name.startswith("fan_0")]
    total = np.sum([z.force_n for z in sectors], axis=0)
    assert total[2] == pytest.approx(-1.0)  # the fastest speed by default, downwards
    assert math.hypot(total[0], total[1]) < 0.2  # swirl turns around the axis
    assert len(sectors) == 8
    slow = room.default_scenario().model_copy(update={"fan_speed": "low"})
    plan = plan_case(tmp_path / "slow", room, slow, "coarse")
    total = np.sum(
        [
            z.force_n
            for z in plan.selection.devices.momentum
            if z.name.startswith("fan_0")
        ],
        axis=0,
    )
    assert total[2] == pytest.approx(-0.5)
    # A 0.24 m hub (0.2 of 1.2 m) is blocked.
    assert plan.selection.devices.solids.sum() > 0


def test_bladeless_body_with_jet_and_intake(tmp_path, box_room):
    fan = box_room.fans[0].model_dump() | {
        "kind": "bladeless",
        "diameter_m": 0.6,
        "speeds": [{"name": "high", "thrust_n": 0.3}],
    }
    room = _room(box_room, fans=[fan])
    plan = plan_case(tmp_path, room, room.default_scenario(), "medium")
    (body,) = plan.bodies()
    assert body.jet_patch == "jet_0"
    assert body.jet_box[1][2] < body.intake_box[0][2]  # jet below, intake above
    assert plan.body_patches() == ["jet_0", "intake_0"]
    jet = [z for z in plan.selection.devices.momentum if z.name == "fan_0_jet"]
    carried = AIR_DENSITY_KG_M3 * body.primary_flow_m3_s**2 / body.face_area_m2
    assert jet[0].force_n[2] == pytest.approx(-(0.3 - carried))


def test_small_bladeless_falls_back_to_a_disc(tmp_path, box_room):
    fan = box_room.fans[0].model_dump() | {"kind": "bladeless", "diameter_m": 0.2}
    room = _room(box_room, fans=[fan])
    plan = plan_case(tmp_path, room, room.default_scenario(), "coarse")
    assert plan.bodies() == []
    assert any(
        z.name.startswith("fan_0_sector") for z in plan.selection.devices.momentum
    )


def test_each_diffuser_keeps_its_own_temperature(box_room):
    from simulation.loads import resolve_loads

    second = box_room.supplies[0].model_dump() | {
        "name": "Supply 2",
        "centre": [3, 1.5, 2.5],
        "temperature_c": 17,
    }
    room = _room(box_room, supplies=[box_room.supplies[0].model_dump(), second])
    scenario = room.default_scenario().model_copy(update={"supply_c": 14})
    temps = [s.temperature_c for s in resolve_loads(room, scenario).supplies]
    assert temps == [14, 16]  # both moved down 1 K from 15 and 17


def test_hvls_upward_speed_reverses_the_thrust(tmp_path, box_room):
    fan = box_room.fans[0].model_dump() | {
        "kind": "hvls",
        "diameter_m": 1.5,
        "speeds": [
            {"name": "down", "thrust_n": 2.0},
            {"name": "up", "thrust_n": 1.0, "reverse": True},
        ],
    }
    room = _room(box_room, fans=[fan])
    up = room.default_scenario().model_copy(update={"fan_speed": "up"})
    plan = plan_case(tmp_path, room, up, "coarse")
    total = np.sum(
        [
            z.force_n
            for z in plan.selection.devices.momentum
            if z.name.startswith("fan_0")
        ],
        axis=0,
    )
    assert total[2] == pytest.approx(1.0)
