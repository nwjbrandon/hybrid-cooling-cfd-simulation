import pytest

from simulation.case.write_case import (
    plan_case,
    write_cell_sets,
    write_fields,
    write_points,
    write_schemes,
    write_solution,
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
    assert f"({' '.join(map(str, plan.grid.counts))})" in block
    options = (case / "constant/fvOptions").read_text()
    assert "scalarSemiImplicitSource" in options
    assert "vectorSemiImplicitSource" in options  # diffuser jets and fan thrust
    assert "type limitVelocity;" in options
    assert "max 30;" in options
    control = (case / "system/controlDict").read_text()
    assert "type probes;" in control
    assert f"writeInterval {plan.snapshot_every};" in control
    topo = (case / "system/topoSetDict").read_text()
    assert "name supply_0;" in topo
    assert "name return_0;" in topo
    assert "name outlet;" not in topo
    solution = (case / "system/fvSolution").read_text()
    assert "consistent on;" in solution
    assert "p_rgh 0.3;" in solution  # low during the heat ramp
    assert "maxIter 50;" in solution
    assert "type buoyancyTurbSource;" in options
    assert "rho rhok;" in options
    assert "type yPlus;" in control
    assert "monitors" in control
    assert "names (return_0);" in control
    assert "timeStart 1e+09;" in control  # averaging off until a run needs it
    assert "RNGkEpsilon" in (case / "constant/turbulenceProperties").read_text()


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
    assert list(sets.glob("fan_0_sector_*"))
    assert (sets / "supply_0_jet_0").exists()


def test_fields_name_every_patch(plan):
    write_fields(plan, {"supply_0": 4, "return_0": 4})
    velocity = (plan.case_dir / "0/U").read_text()
    assert "supply_0" in velocity
    assert "return_0" in velocity
    epsilon = (plan.case_dir / "0/epsilon").read_text()
    assert "mixingLength 0.05;" in epsilon  # 0.1 of a 0.5 m square face
    # The 4-way diffuser is the gross face carrying the exact flow; its momentum
    # comes from sources in the cells below it (part 04).
    assert "type flowRateInletVelocity;" in velocity
    assert "volumetricFlowRate 0.1;" in velocity


def test_straight_supply_uses_flow_rate(tmp_path, box_room):
    supply = box_room.supplies[0].model_copy(update={"throw": "straight"})
    room = box_room.model_copy(update={"supplies": [supply]})
    plan = plan_case(tmp_path, room, room.default_scenario(), "coarse")
    write_fields(plan, {"supply_0": 4, "return_0": 4})
    assert "volumetricFlowRate 0.1;" in (tmp_path / "0/U").read_text()
    temperature = (plan.case_dir / "0/T").read_text()
    assert "uniform 288.1500" in temperature


def test_relaxation_rises_after_the_ramp(plan):
    write_system(plan, cores=1)
    write_solution(plan, after_ramp=True)
    solution = (plan.case_dir / "system/fvSolution").read_text()
    assert "p_rgh 0.7;" in solution
    assert "U 0.5;" in solution
    assert "momentumPredictor on;" in solution


def test_two_returns_get_a_design_flow_and_a_reference(tmp_path, box_room):
    second = box_room.returns[0].model_copy(
        update={"name": "Return 2", "centre": (0.5, 1.5, 2.5), "size": (0.5, 0.25, 0)}
    )
    room = box_room.model_copy(update={"returns": [box_room.returns[0], second]})
    plan = plan_case(tmp_path, room, room.default_scenario(), "coarse")
    flows = plan.return_flows()
    assert flows[0] is None  # the bigger grille is the pressure reference
    assert flows[1] == pytest.approx(0.1 / 3)  # a third of the area, a third of 0.1
    write_fields(plan, {"supply_0": 4, "return_0": 4, "return_1": 2})
    velocity = (tmp_path / "0/U").read_text()
    assert "type flowRateOutletVelocity;" in velocity
    assert "volumetricFlowRate 0.03333333;" in velocity
    pressure = (tmp_path / "0/p_rgh").read_text()
    assert pressure.count("fixedFluxPressure") >= 2


def test_realizable_option(tmp_path, box_room):
    plan = plan_case(
        tmp_path, box_room, box_room.default_scenario(), "coarse", "realizable"
    )
    write_system(plan, cores=1)
    assert "realizableKE" in (tmp_path / "constant/turbulenceProperties").read_text()


def test_monitor_points_are_air_cells_at_head_height(plan):
    points = plan.monitor_points()
    assert 6 <= len(points) <= 9
    centres = {
        tuple(round(c, 6) for c in p) for p in plan.grid.centres()[plan.selection.fluid]
    }
    assert all(point in centres for point in points)
    assert len({p[2] for p in points}) == 1


def test_turbulence_schemes_go_second_order(plan):
    write_system(plan, cores=1)
    schemes = plan.case_dir / "system/fvSchemes"
    assert "div(phi,k) bounded Gauss upwind;" in schemes.read_text()
    write_schemes(plan, second_order_turbulence=True)
    assert "div(phi,k) bounded Gauss limitedLinear 1;" in schemes.read_text()


def test_points_follow_the_graded_lines(plan):
    (plan.case_dir / "constant/polyMesh").mkdir(parents=True)
    write_points(plan)
    text = (plan.case_dir / "constant/polyMesh/points").read_text()
    nx, ny, nz = plan.grid.counts
    count = (nx + 1) * (ny + 1) * (nz + 1)
    assert f"\n{count}\n(" in text
    rows = [line for line in text.splitlines() if line.startswith("(") and line != "("]
    first, second = (
        tuple(float(v) for v in row.strip("()").split()) for row in rows[:2]
    )
    assert first == pytest.approx(plan.grid.origin)
    assert second == pytest.approx((plan.grid.x[1], plan.grid.y[0], plan.grid.z[0]))
    # Point (0, 1, 0) comes after the first row of nx + 1 points.
    row = tuple(float(v) for v in rows[nx + 1].strip("()").split())
    assert row == pytest.approx((plan.grid.x[0], plan.grid.y[1], plan.grid.z[0]))


def test_supply_faces_carry_no_turbulent_heat_diffusion(plan):
    write_fields(plan, {"supply_0": 4, "return_0": 4})
    alphat = (plan.case_dir / "0/alphat").read_text()
    supply = alphat[alphat.index("supply_0") :]
    assert "type fixedValue;" in supply[: supply.index("}")]


def test_wall_grille_at_the_ceiling_takes_no_ceiling_faces(tmp_path, box_room):
    """Validation V2 found a wall slot also taking the ceiling row beside it."""
    from simulation.case.write_case import _face_box
    from simulation.room import Supply

    slot = Supply(
        name="Slot",
        kind="grille",
        centre=(0, 1.0, 2.4),
        size=(0, 1.0, 0.2),
        flow_m3_h=100,
        temperature_c=15,
    )
    plan = plan_case(tmp_path / "case", box_room, box_room.default_scenario(), "coarse")
    low, high = _face_box(slot, plan.grid)
    first_ceiling_face_x = plan.grid.lines(0)[1] / 2
    assert high[0] < first_ceiling_face_x  # across the wall: under half a cell
    assert low[2] <= 2.3
    assert high[2] >= 2.5


def test_turbulence_has_floors_for_k_and_epsilon(plan):
    write_system(plan, cores=2)
    text = (plan.case_dir / "constant/turbulenceProperties").read_text()
    assert "epsilonMin 1e-07;" in text
    assert "kMin 1e-08;" in text


def test_each_opening_takes_its_own_air_beyond(tmp_path, box_room):
    """Outdoors stays outdoors; a neighbour (a terminal drill-down) brings its own."""
    from simulation.room import Opening

    x1, y1 = box_room.footprint[1]
    outdoors = Opening(
        name="Outdoors",
        kind="open_side",
        model="O1",
        centre=(x1 / 2, 0, 1),
        size=(1, 0, 2),
    )
    neighbour = Opening(
        name="Neighbour",
        kind="open_side",
        model="O1",
        centre=(x1, y1 / 2, 1),
        size=(0, 1, 2),
        connects_to="hall",
        outside_c=21.5,
        outside_co2_ppm=150,
        outside_pressure_pa=0.6,
    )
    room = box_room.model_copy(update={"openings": [outdoors, neighbour]})
    plan = plan_case(tmp_path, room, room.default_scenario(), "coarse")
    write_fields(plan, {"supply_0": 4, "return_0": 4})
    t = (tmp_path / "0/T").read_text()
    outdoor_k = room.default_scenario().outdoor_c + 273.15
    assert f"inletValue uniform {outdoor_k:.4f};" in t
    assert "inletValue uniform 294.6500;" in t
    assert "p0 uniform 0.5;" in (tmp_path / "0/p_rgh").read_text()
    assert "p0 uniform 0;" in (tmp_path / "0/p_rgh").read_text()
    co2 = (tmp_path / "0/co2").read_text()
    assert "inletValue uniform 150;" in co2
    assert "inletValue uniform 0;" in co2
