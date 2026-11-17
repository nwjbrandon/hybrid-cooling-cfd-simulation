from pathlib import Path

import numpy as np
import pytest

from simulation.case.device_zones import inward_normal
from simulation.case.mesh_grid import grid_for_room
from simulation.case.select_cells import crevices, main_air, select_cells
from simulation.case.write_case import (
    _create_patches,
    _face_sets,
    plan_case,
    write_fields,
)
from simulation.checks import run_checks
from simulation.energy_balance import zone_energy_balance
from simulation.loads import resolve_loads
from simulation.room import Room
from simulation.room_source import resolve_file

CABIN = Path("rooms/cabin-narrow-body.yaml")


def cabin() -> tuple[Room, object]:
    resolved = resolve_file(CABIN)
    return resolved.room, resolved.find_scenario("cruise").scenario


def test_both_templates_load_without_warnings():
    from simulation.room_checks import check_room

    for name in ("narrow-body", "wide-body"):
        room = resolve_file(Path(f"rooms/templates/cabin-{name}.yaml")).room
        assert room.kind == "cabin"
        assert room.periodic
        assert check_room(room) == []
    room, _ = cabin()
    assert len(room.people) == 24


def test_cabin_rules():
    room, _ = cabin()
    data = room.model_dump()
    with pytest.raises(ValueError, match="needs its cross-section"):
        Room.model_validate({**data, "section": None})
    with pytest.raises(ValueError, match="within the room's height"):
        Room.model_validate({**data, "height_m": 2.0})
    door = {"name": "End", "centre": [0, 1.8, 1], "size": [0, 0.8, 1.9]}
    with pytest.raises(ValueError, match="on a periodic end"):
        Room.model_validate({**data, "openings": [door]})


def test_section_cells_and_crevices():
    room, scenario = cabin()
    grid = grid_for_room(room, "coarse")
    centres = grid.centres()
    selection = select_cells(room, resolve_loads(room, scenario), grid)
    fluid = np.zeros(len(centres), dtype=bool)
    fluid[selection.fluid] = True
    # Nothing outside the lining: not under the bins' corner nor above the crown.
    corner = (centres[:, 1] < 0.2) & (centres[:, 2] > 1.7)
    assert not (fluid & corner).any()
    # A one-cell-high pocket is made solid; a lone pocket is dropped.
    nx, ny, nz = grid.counts
    test = np.zeros((nz, ny, nx), dtype=bool)
    test[2:6, 2:6, 2:6] = True
    test[0, 0, 0] = True  # alone: a crevice and a pocket
    flat = test.ravel()
    assert crevices(flat, grid).sum() == 1
    assert main_air(flat, grid).sum() == 64


def test_devices_face_into_the_cabin():
    room, _ = cabin()
    left, right = room.supplies[0], room.supplies[1]
    assert inward_normal(left.centre, left.size, room)[1] == (0.0, 1.0, 0.0)
    assert inward_normal(right.centre, right.size, room)[1] == (0.0, -1.0, 0.0)


def test_cyclic_ends(tmp_path):
    room, scenario = cabin()
    plan = plan_case(tmp_path, room, scenario, "coarse")
    assert plan.cyclic_patches() == ["end_low", "end_high"]
    patches = {p["name"]: p for p in _create_patches(plan)["patches"]}
    low = patches["end_low"]["patchInfo"]
    assert low["type"] == "cyclic"
    assert low["neighbourPatch"] == "end_high"
    assert low["separationVector"] == (3.16, 0, 0)
    assert patches["end_high"]["patchInfo"]["separationVector"] == (-3.16, 0, 0)
    assert any(a["name"] == "end_low" for a in _face_sets(plan)["actions"])
    write_fields(
        plan, {f"supply_{i}": 1 for i in range(2)} | {"return_0": 1, "return_1": 1}
    )
    assert "end_low\n    {\n        type cyclic;" in (tmp_path / "0/U").read_text()


def test_cabin_air_is_thinner(tmp_path):
    room, cruise = cabin()
    ground = resolve_file(CABIN).scenario
    thin = resolve_loads(room, cruise)
    assert thin.air.density_kg_m3 == pytest.approx(0.885, abs=0.01)
    assert resolve_loads(room, ground).air.density_kg_m3 == 1.2
    # The same flow carries a third less heat away, so the cabin runs warmer.
    rise = zone_energy_balance(thin).room_c - thin.supplies[0].temperature_c
    sea = zone_energy_balance(resolve_loads(room, ground))
    assert rise == pytest.approx(1.356 * (sea.room_c - sea.supply_c), rel=0.02)
    plan = plan_case(tmp_path, room, cruise, "coarse")
    from simulation.case.write_case import _transport

    assert _transport(plan)["nu"] == pytest.approx(2.05e-5, rel=0.03)


def test_gaspers_switch_without_changing_the_main_supply():
    room, cruise = cabin()
    off = resolve_loads(room, cruise)
    on = resolve_loads(room, cruise.model_copy(update={"gaspers_on": True}))
    assert len(off.supplies) == 2
    assert len(on.supplies) == 18
    assert on.supplies[0].flow_m3_s == pytest.approx(off.supplies[0].flow_m3_s)
    gasper = on.supplies[2]
    assert gasper.flow_m3_s == pytest.approx(2.38 / 3600)


def test_cabin_checks():
    seats = [
        {"operative_c": 22.0, "head_ankle_k": 1.0, "speed_max_m_s": 0.2},
        {"operative_c": 25.0, "head_ankle_k": 3.1, "speed_max_m_s": 0.4},
    ]
    summary = {
        "occupied": {"air_c": {"mean": 23}, "pct_pmv_adjusted_within_0_5": 90},
        "energy": {"error_pct": 0.1},
        "settled": True,
        "convergence": {},
        "cabin": {"seats": seats},
    }
    checks = {c.name: c for c in run_checks(summary)}
    assert checks["Cabin temperature"].status == "amber"
    assert checks["Head to ankle"].status == "red"
    assert checks["Air speed at the head"].status == "amber"
