import pytest

from simulation.case.write_case import (
    plan_case,
    write_cell_sets,
    write_fields,
    write_system,
)


@pytest.fixture
def plan(tmp_path, box_room):
    return plan_case(tmp_path / "case", box_room, box_room.default_scenario(), "coarse")


def test_system_files(plan):
    write_system(plan, cores=4)
    case = plan.case_dir
    for name in ("controlDict", "fvSchemes", "fvSolution", "blockMeshDict"):
        assert (case / "system" / name).exists()
    assert "numberOfSubdomains 4;" in (case / "system/decomposeParDict").read_text()
    block = (case / "system/blockMeshDict").read_text()
    assert "(16 12 10)" in block
    options = (case / "constant/fvOptions").read_text()
    assert "scalarSemiImplicitSource" in options
    assert "vectorFixedValueConstraint" in options
    control = (case / "system/controlDict").read_text()
    assert "type probes;" in control
    assert f"writeInterval {plan.snapshot_every};" in control
    topo = (case / "system/topoSetDict").read_text()
    assert "name supply_0;" in topo
    assert "name outlet;" in topo


def test_heat_source_rate_is_watts_over_rho_cp(plan):
    write_system(plan, cores=1)
    options = (plan.case_dir / "constant/fvOptions").read_text()
    people = plan.selection.heat[0]
    assert f"explicit table ((0 0) (300 {people.watts / (1.2 * 1006):.8g}));" in options


def test_cell_sets(plan):
    write_cell_sets(plan)
    sets = plan.case_dir / "constant/polyMesh/sets"
    fluid = (sets / "fluid").read_text()
    assert f"\n{len(plan.selection.fluid)}\n(" in fluid
    assert (sets / "fan_0").exists()


def test_fields_name_every_patch(plan):
    write_fields(plan, {"supply_0": 4, "outlet": 4})
    velocity = (plan.case_dir / "0/U").read_text()
    assert "supply_0" in velocity
    assert "outlet" in velocity
    # 0.1 m³/s down through 4 faces of 0.25 m x 0.25 m, then 2.5 times that outward.
    assert "type cylindricalInletVelocity;" in velocity
    assert "axialVelocity 0.4;" in velocity
    assert "radialVelocity 1;" in velocity


def test_straight_supply_uses_flow_rate(tmp_path, box_room):
    supply = box_room.supplies[0].model_copy(update={"throw": "straight"})
    room = box_room.model_copy(update={"supplies": [supply]})
    plan = plan_case(tmp_path, room, room.default_scenario(), "coarse")
    write_fields(plan, {"supply_0": 4, "outlet": 4})
    assert "volumetricFlowRate 0.1;" in (tmp_path / "0/U").read_text()
    temperature = (plan.case_dir / "0/T").read_text()
    assert "uniform 288.1500" in temperature
