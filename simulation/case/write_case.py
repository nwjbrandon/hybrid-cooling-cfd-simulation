"""Write an OpenFOAM case for a room and scenario.

The case runs `buoyantBoussinesqSimpleFoam`: steady, incompressible air with
buoyancy from the Boussinesq approximation and RNG k-epsilon turbulence (or
realizable k-epsilon, as an option), with buoyancy production of turbulence
added by `buoyancyTurbSource` [Zhang07, OF-bTS]. Pressure-velocity coupling is
SIMPLEC; relaxation starts low while the heat sources ramp up, then rises
[ChenSrebric02]. Each return grille is its own patch: all but one take a design
flow, and one stays the pressure reference [OF-prgh]. Temperatures are in
kelvin inside the case.
"""

import math
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from simulation.case.air_quality import SCALARS, scalar_functions, supply_value
from simulation.case.foam_format import foam_file
from simulation.case.mesh_grid import MeshGrid, MeshPreset, grid_for_room
from simulation.case.select_cells import CellSelection, opening_area_m2, select_cells
from simulation.case.slice_layers import layer_cells
from simulation.case.volume_points import VolumeSampling, volume_sampling
from simulation.constants import (
    AIR_DENSITY_KG_M3,
    AIR_PRANDTL,
    GRAVITY_M_S2,
    TURBULENT_PRANDTL,
)
from simulation.energy_balance import ZoneEstimate, zone_energy_balance
from simulation.humidity import humidity_ratio
from simulation.loads import (
    Loads,
    SupplyLoad,
    resolve_loads,
    return_flows,
    solve_target,
)
from simulation.openings import OpeningGeometry, opening_geometry
from simulation.room import Partition, Placed, Room, Scenario

SOLVER = "buoyantBoussinesqSimpleFoam"
KELVIN = 273.15
WALL_PATCHES = ("floor", "ceiling", "walls")
CYCLIC_PATCHES = ("end_low", "end_high")
"""A periodic section's ends along x: air leaving one comes in at the other."""
OUTLET_PATCH = "outlet"
"""The single return patch of format-1 runs; new runs have `return_<i>` patches."""
TURBULENCE_MODELS = {"rng": "RNGkEpsilon", "realizable": "realizableKE"}
MONITOR_HEIGHT_M = 1.1
MONITOR_GRID = 3
AVERAGE_ITERATIONS = 1500
NEVER = 1e9
STILL_AIR = "uniform (1e-06 1e-06 0)"
"""The starting velocity: still air, but never exactly vertical.

OpenFOAM's `buoyancyTurbSource` (epsilon) takes tanh(|u / v|), horizontal over
vertical speed, with no guard on v (its source, master branch, read in PR 17);
the solve gives every cell a vertical speed before the source is used, except
a cabin's one-layer crevices, which `select_cells` makes solid."""
# Relaxation while the heat sources ramp up, then after [ChenSrebric02].
RELAX_RAMP = {"p_rgh": 0.3, "U": 0.3, "T": 0.5, "turbulence": 0.7}
RELAX_AFTER = {"p_rgh": 0.7, "U": 0.5, "T": 0.7, "turbulence": 0.7}
MAX_ITERATIONS: dict[str, int] = {
    "coarse": 5000,
    "medium": 6000,
    "fine": 8000,
    "facility": 6000,
}
# A ceiling diffuser's outward speed against its downward speed: about 20° below
# the ceiling, so the air spreads along it before it falls.
RADIAL_TO_AXIAL = 2.5
# Heat sources ramp up over the first iterations, so the flow can start moving
# before a strong source heats still air; all at once, 12 kW of consoles diverged.
HEAT_RAMP_ITERATIONS = 300
INITIAL_K_M2_S2 = 1e-4
INITIAL_EPSILON_M2_S3 = 1e-5


@dataclass(frozen=True)
class CasePlan:
    """What the case was built from, for the later meshing and solving steps."""

    case_dir: Path
    room: Room
    scenario: Scenario
    preset: MeshPreset
    grid: MeshGrid
    loads: Loads
    zone: ZoneEstimate
    selection: CellSelection
    max_iterations: int
    turbulence: str = "rng"

    @property
    def snapshot_every(self) -> int:
        """Return how many iterations apart the probes record the flow."""
        return max(50, self.max_iterations // 40)

    def cyclic_patches(self) -> list[str]:
        """Return the two repeating ends of a periodic cabin section, or none."""
        return list(CYCLIC_PATCHES) if self.room.periodic else []

    def supply_patches(self) -> list[str]:
        """Return the supply patch names, one per diffuser."""
        return [f"supply_{i}" for i in range(len(self.loads.supplies))]

    def bodies(self) -> list:
        """Return the bladeless fan bodies, each with a jet and an intake patch."""
        return self.selection.devices.bodies if self.selection.devices else []

    def body_patches(self) -> list[str]:
        """Return the bladeless jet and intake patch names."""
        return [n for b in self.bodies() for n in (b.jet_patch, b.intake_patch)]

    @cached_property
    def openings(self) -> list[OpeningGeometry]:
        """Return the open doors and sides, with their buffers (part 05)."""
        return opening_geometry(self.room)

    def opening_patches(self) -> list[str]:
        """Return the patch names where outside air comes and goes, one per opening."""
        return [shape.patch for shape in self.openings]

    def baffles(self) -> list[OpeningGeometry]:
        """Return the O2 openings, whose wall within the buffer is a baffle."""
        return [shape for shape in self.openings if shape.buffer_low is not None]

    def return_patches(self) -> list[str]:
        """Return the return patch names, one per grille."""
        return [f"return_{i}" for i in range(len(self.room.returns))]

    def return_flows(self) -> list[float | None]:
        """Return each grille's design flow (m³/s), None for the pressure reference."""
        return return_flows(self.room, self.loads.supply_flow_m3_s())

    @cached_property
    def volume_sampling(self) -> VolumeSampling:
        """Return the air cells the 3D replay records at each snapshot."""
        return volume_sampling(self.grid, self.selection.fluid)

    @cached_property
    def monitor_points_cached(self) -> list[tuple[float, float, float]]:
        """Return `monitor_points()`, worked out once."""
        return self.monitor_points()

    def monitor_points(self) -> list[tuple[float, float, float]]:
        """Return the occupied-zone points watched to judge convergence.

        A 3 by 3 spread over the footprint at seated head height, each moved to the
        nearest air cell's centre, so a point never sits in an obstacle.
        """
        centres = self.grid.centres()[self.selection.fluid]
        level = np.abs(centres[:, 2] - MONITOR_HEIGHT_M)
        layer = centres[level <= level.min() + 1e-9]
        xs = [p[0] for p in self.room.footprint]
        ys = [p[1] for p in self.room.footprint]
        points: list[tuple[float, float, float]] = []
        for j in range(MONITOR_GRID):
            for i in range(MONITOR_GRID):
                x = min(xs) + (i + 0.5) * (max(xs) - min(xs)) / MONITOR_GRID
                y = min(ys) + (j + 0.5) * (max(ys) - min(ys)) / MONITOR_GRID
                nearest = layer[
                    np.argmin((layer[:, 0] - x) ** 2 + (layer[:, 1] - y) ** 2)
                ]
                point = tuple(round(float(c), 6) for c in nearest)
                if point not in points:
                    points.append(point)  # type: ignore[arg-type]
        return points


def plan_case(
    case_dir: Path,
    room: Room,
    scenario: Scenario,
    preset: MeshPreset,
    turbulence: str = "rng",
) -> CasePlan:
    """Resolve the loads, size the grid and pick the cells for a case."""
    room = room.for_scenario(scenario)
    if scenario.target_room_c is not None:
        scenario = solve_target(room, scenario)
    loads = resolve_loads(room, scenario)
    zone = zone_energy_balance(loads)
    grid = grid_for_room(room, preset)
    selection = select_cells(room, loads, grid)
    return CasePlan(
        case_dir=case_dir,
        room=room,
        scenario=scenario,
        preset=preset,
        grid=grid,
        loads=loads,
        zone=zone,
        selection=selection,
        max_iterations=MAX_ITERATIONS[preset],
        turbulence=turbulence,
    )


def write_system(plan: CasePlan, cores: int) -> None:
    """Write `system/` and `constant/`: everything except the mesh and fields."""
    case = plan.case_dir
    write_control(plan)
    write_schemes(plan, second_order_turbulence=False)
    write_solution(plan, after_ramp=False)
    foam_file(case / "system/blockMeshDict", "dictionary", _block_mesh(plan.grid))
    foam_file(
        case / "system/decomposeParDict",
        "dictionary",
        {"numberOfSubdomains": cores, "method": "scotch"},
    )
    foam_file(case / "system/topoSetDict", "dictionary", _face_sets(plan))
    foam_file(case / "system/createPatchDict", "dictionary", _create_patches(plan))
    if plan.baffles() or plan.room.partitions:
        foam_file(
            case / "system/createBafflesDict", "dictionary", _create_baffles(plan)
        )
    foam_file(
        case / "constant/g",
        "uniformDimensionedVectorField",
        {"dimensions": "[0 1 -2 0 0 0 0]", "value": (0, 0, -GRAVITY_M_S2)},
    )
    foam_file(case / "constant/transportProperties", "dictionary", _transport(plan))
    foam_file(
        case / "constant/turbulenceProperties",
        "dictionary",
        {
            "simulationType": "RAS",
            "RAS": {
                "RASModel": TURBULENCE_MODELS[plan.turbulence],
                "turbulence": True,
                "printCoeffs": True,
                # Floors for k and epsilon. Under a stable layer of cold supply air
                # the buoyancy term drives epsilon to zero faster than k, and
                # nu_t = C_mu k^2 / epsilon runs away (the L-shaped lounge diverged
                # at iteration 45). 1e-7 m²/s³ is below still room air's epsilon.
                "kMin": 1e-8,
                "epsilonMin": 1e-7,
            },
        },
    )
    foam_file(case / "constant/fvOptions", "dictionary", _sources(plan))


def write_points(plan: CasePlan) -> None:
    """Move the uniform `blockMesh` points onto the graded grid's lines.

    Call this straight after `blockMesh`: it numbers points
    `i + (nx+1)(j + (ny+1)k)`, so only their positions change.
    """
    path = plan.case_dir / "constant/polyMesh/points"
    grid = plan.grid
    z, y, x = np.meshgrid(grid.lines(2), grid.lines(1), grid.lines(0), indexing="ij")
    points = np.column_stack([x.ravel(), y.ravel(), z.ravel()])
    header = (
        "FoamFile\n{\n    version 2.0;\n    format ascii;\n    class vectorField;\n"
        '    location "constant/polyMesh";\n    object points;\n}\n\n'
    )
    body = "\n".join(f"({p[0]:.9g} {p[1]:.9g} {p[2]:.9g})" for p in points)
    path.write_text(f"{header}{len(points)}\n(\n{body}\n)\n")


def write_cell_sets(plan: CasePlan) -> None:
    """Write the air cells and every source zone as cellSets for `setsToZones`.

    Call this after `blockMesh`, which clears `constant/polyMesh`.
    """
    sets_dir = plan.case_dir / "constant/polyMesh/sets"
    _cell_set(sets_dir, "fluid", plan.selection.fluid)
    zones = [
        *plan.selection.heat,
        *plan.selection.fans,
        *_device_zones(plan),
        *plan.selection.envelope,
        *plan.selection.surfaces,
        *plan.selection.porosity,
    ]
    for zone in zones:
        _cell_set(sets_dir, zone.name, zone.labels)


def write_fields(plan: CasePlan, patch_faces: dict[str, int]) -> None:
    """Write the starting fields in `0/`, once the patches exist.

    `patch_faces` is each patch's face count, which sets a radial diffuser's
    downward speed so that its flow is exact.
    """
    start_k = plan.zone.room_c + KELVIN
    walls = "(" + "|".join([*WALL_PATCHES, "baffle_.*"]) + ")"
    supplies = list(zip(plan.supply_patches(), plan.loads.supplies, strict=True))
    returns = list(zip(plan.return_patches(), plan.return_flows(), strict=True))
    supply_areas = {
        patch: opening_area_m2(item.bounds(), plan.grid, plan.selection.fluid)
        for patch, item in zip(plan.supply_patches(), plan.room.supplies, strict=True)
    }
    # A ceiling diffuser too small on this grid for momentum zones keeps the first
    # plan's radial inlet; every other supply is the gross face plus its momentum.
    devices = plan.selection.devices
    jets = {z.name.split("_jet_")[0] for z in devices.momentum} if devices else set()
    boxes = (
        {z.name.rsplit("_box", 1)[0] for z in devices.velocity} if devices else set()
    )
    legacy = {
        patch
        for patch, supply in supplies
        if supply.throw == "radial" and patch not in jets and patch not in boxes
    }

    def field(
        name: str,
        cls: str,
        dims: str,
        internal: str,
        wall: dict,
        inlet,
        out,
        designed=None,
        jet=None,
        intake=None,
        opening=None,
    ):
        boundary = {f'"{walls}"': wall}
        for patch in plan.cyclic_patches():
            boundary[patch] = {"type": "cyclic"}
        for shape in plan.openings:
            boundary[shape.patch] = (
                out
                if opening is None
                else opening(shape)
                if callable(opening)
                else opening
            )
        for patch, supply in supplies:
            boundary[patch] = inlet(supply, patch)
        for patch, flow in returns:
            boundary[patch] = (
                out if flow is None or designed is None else designed(flow)
            )
        for body in plan.bodies():
            boundary[body.jet_patch] = jet(body) if jet else wall
            boundary[body.intake_patch] = intake(body) if intake else out
        foam_file(
            plan.case_dir / "0" / name,
            cls,
            {
                "dimensions": dims,
                "internalField": internal,
                "boundaryField": boundary,
            },
        )

    zero_vector = "uniform (0 0 0)"
    field(
        "U",
        "volVectorField",
        "[0 1 -1 0 0 0 0]",
        # A tiny horizontal start: buoyancyTurbSource divides by the horizontal
        # speed, which is exactly 0 on a fan's axis when the mesh is symmetric
        # about it (Level 7 crashed on iteration 1), so it never starts at 0.
        STILL_AIR,
        {"type": "noSlip"},
        lambda s, patch: _supply_velocity(
            s,
            patch,
            patch_faces,
            plan.grid,
            supply_areas.get(patch, 0.0),
            legacy_radial=patch in legacy,
        ),
        {"type": "inletOutlet", "inletValue": zero_vector, "value": zero_vector},
        lambda flow: {
            "type": "flowRateOutletVelocity",
            "volumetricFlowRate": round(flow, 8),
            "value": zero_vector,
        },
        jet=lambda b: {
            "type": "flowRateInletVelocity",
            "volumetricFlowRate": round(b.primary_flow_m3_s, 8),
            "value": zero_vector,
        },
        intake=lambda b: {
            "type": "flowRateOutletVelocity",
            "volumetricFlowRate": round(b.primary_flow_m3_s, 8),
            "value": zero_vector,
        },
        opening={"type": "pressureInletOutletVelocity", "value": zero_vector},
    )
    field(
        "T",
        "volScalarField",
        "[0 0 0 1 0 0 0]",
        f"uniform {start_k:.4f}",
        {"type": "zeroGradient"},
        lambda s, _: {
            "type": "fixedValue",
            "value": f"uniform {s.temperature_c + KELVIN:.4f}",
        },
        {
            "type": "inletOutlet",
            "inletValue": f"uniform {start_k:.4f}",
            "value": f"uniform {start_k:.4f}",
        },
        jet=lambda b: {
            # The jet blows out the air the intake drew in, at its mean temperature.
            "type": "outletMappedUniformInlet",
            "outlets": {b.intake_patch: {"fraction": 1}},
            "value": f"uniform {start_k:.4f}",
        },
        opening=lambda shape: {
            "type": "inletOutlet",
            "inletValue": f"uniform {_beyond_k(plan, shape):.4f}",
            "value": f"uniform {_beyond_k(plan, shape):.4f}",
        },
    )

    field(
        "p_rgh",
        "volScalarField",
        "[0 2 -2 0 0 0 0]",
        "uniform 0",
        {"type": "fixedFluxPressure", "value": "uniform 0"},
        lambda s, _: {"type": "fixedFluxPressure", "value": "uniform 0"},
        {"type": "fixedValue", "value": "uniform 0"},
        lambda flow: {"type": "fixedFluxPressure", "value": "uniform 0"},
        jet=lambda b: {"type": "fixedFluxPressure", "value": "uniform 0"},
        intake=lambda b: {"type": "fixedFluxPressure", "value": "uniform 0"},
        # Outside air at rest: p_rgh is uniform there (its own hydrostatic head is
        # in p_rgh's definition), less the dynamic head where air comes in.
        # A neighbouring space (a terminal drill-down) adds its pressure above
        # still outdoor air at the room's floor, kinematic like p_rgh.
        opening=lambda shape: {
            "type": "totalPressure",
            "p0": f"uniform {_beyond_p(shape):.6g}",
            "value": f"uniform {_beyond_p(shape):.6g}",
        },
    )
    field(
        "p",
        "volScalarField",
        "[0 2 -2 0 0 0 0]",
        "uniform 0",
        {"type": "calculated", "value": "uniform 0"},
        lambda s, _: {"type": "calculated", "value": "uniform 0"},
        {"type": "calculated", "value": "uniform 0"},
        jet=lambda b: {"type": "calculated", "value": "uniform 0"},
        intake=lambda b: {"type": "calculated", "value": "uniform 0"},
    )
    for name in SCALARS:
        value = supply_value(plan, name)
        zero = "uniform 0"
        field(
            name,
            "volScalarField",
            "[0 0 0 0 0 0 0]",
            zero,
            {"type": "zeroGradient"},
            lambda s, _, v=value: {"type": "fixedValue", "value": f"uniform {v:.6g}"},
            {"type": "inletOutlet", "inletValue": zero, "value": zero},
            jet=lambda b: {
                "type": "outletMappedUniformInlet",
                "outlets": {b.intake_patch: {"fraction": 1}},
                "value": "uniform 0",
            },
            opening=lambda shape, n=name: {
                "type": "inletOutlet",
                "inletValue": f"uniform {outdoor_scalar(plan, n, shape):.6g}",
                "value": f"uniform {outdoor_scalar(plan, n, shape):.6g}",
            },
        )
    k = f"uniform {INITIAL_K_M2_S2}"
    epsilon = f"uniform {INITIAL_EPSILON_M2_S3}"
    field(
        "k",
        "volScalarField",
        "[0 2 -2 0 0 0 0]",
        k,
        {"type": "kqRWallFunction", "value": k},
        lambda s, _: {
            "type": "turbulentIntensityKineticEnergyInlet",
            "intensity": 0.05,
            "value": k,
        },
        {"type": "inletOutlet", "inletValue": k, "value": k},
        jet=lambda b: {
            "type": "turbulentIntensityKineticEnergyInlet",
            "intensity": 0.05,
            "value": k,
        },
    )
    field(
        "epsilon",
        "volScalarField",
        "[0 2 -3 0 0 0 0]",
        epsilon,
        {"type": "epsilonWallFunction", "value": epsilon},
        lambda s, _: {
            "type": "turbulentMixingLengthDissipationRateInlet",
            "mixingLength": round(mixing_length_m(s.size), 4),
            "value": epsilon,
        },
        {"type": "inletOutlet", "inletValue": epsilon, "value": epsilon},
        jet=lambda b: {
            "type": "turbulentMixingLengthDissipationRateInlet",
            "mixingLength": round(0.1 * math.sqrt(b.face_area_m2), 4),
            "value": epsilon,
        },
    )
    field(
        "nut",
        "volScalarField",
        "[0 2 -1 0 0 0 0]",
        "uniform 0",
        {"type": "nutkWallFunction", "value": "uniform 0"},
        lambda s, _: {"type": "calculated", "value": "uniform 0"},
        {"type": "calculated", "value": "uniform 0"},
        jet=lambda b: {"type": "calculated", "value": "uniform 0"},
        intake=lambda b: {"type": "calculated", "value": "uniform 0"},
    )
    field(
        "alphat",
        "volScalarField",
        "[0 2 -1 0 0 0 0]",
        "uniform 0",
        {"type": "calculated", "value": "uniform 0"},
        # No turbulent diffusion through a supply face: the supply's heat is carried
        # by its flow, and a fixed 15 °C face would otherwise draw heat out of the
        # warm air next to it, which the energy balance can't see.
        lambda s, _: {"type": "fixedValue", "value": "uniform 0"},
        {"type": "calculated", "value": "uniform 0"},
        jet=lambda b: {"type": "fixedValue", "value": "uniform 0"},
        intake=lambda b: {"type": "calculated", "value": "uniform 0"},
    )


def _beyond_k(plan: CasePlan, shape: OpeningGeometry) -> float:
    return shape.opening.beyond_c(plan.loads.outdoor_c) + KELVIN


def _beyond_p(shape: OpeningGeometry) -> float:
    return shape.opening.outside_pressure_pa / AIR_DENSITY_KG_M3


def outdoor_scalar(
    plan: CasePlan, field: str, shape: OpeningGeometry | None = None
) -> float:
    """Return a scalar's value in the outside air coming in through an opening.

    CO2 is ppm above outdoor (0, or a neighbour's `outside_co2_ppm`) and age
    starts at the opening (0). Moisture (g/kg above the supply) is the outdoor
    humidity ratio less the room's at its design RH, plus the people's rise
    over the supply; a neighbouring space is taken at the room's design RH at
    its own temperature.
    """
    beyond = shape.opening if shape is not None else None
    if field == "co2":
        return (beyond.outside_co2_ppm or 0.0) if beyond else 0.0
    if field != "h2o":
        return 0.0
    loads = plan.loads
    outdoor = float(
        humidity_ratio(loads.outdoor_c, plan.scenario.outdoor_rh_pct)
        if beyond is None or beyond.outside_c is None
        else humidity_ratio(beyond.outside_c, plan.scenario.rh_pct)
    )
    room = float(humidity_ratio(plan.zone.room_c, plan.scenario.rh_pct))
    flow = loads.supply_flow_m3_s()
    moisture = sum(p.moisture_kg_s for p in loads.people)
    rise = moisture / (AIR_DENSITY_KG_M3 * flow) if flow > 0 else 0.0
    return 1000 * (outdoor - room + rise)


def _supply_velocity(
    supply: SupplyLoad,
    patch: str,
    patch_faces: dict[str, int],
    grid: MeshGrid,
    area_m2: float,
    legacy_radial: bool = True,
) -> dict:
    if supply.throw == "radial" and legacy_radial:
        dx, dy, _ = grid.spacing
        area = area_m2 or patch_faces[patch] * dx * dy
        down = supply.flow_m3_s / area
        return {
            "type": "cylindricalInletVelocity",
            "origin": supply.centre,
            "axis": (0, 0, -1),
            "axialVelocity": down,
            "radialVelocity": RADIAL_TO_AXIAL * down,
            "rpm": 0,
            "value": "uniform (0 0 0)",
        }
    return {
        "type": "flowRateInletVelocity",
        "volumetricFlowRate": supply.flow_m3_s,
        "value": "uniform (0 0 0)",
    }


def write_control(
    plan: CasePlan,
    average_from: int | None = None,
    end_time: int | None = None,
    write_every: int | None = None,
) -> None:
    """Write `system/controlDict`; with `average_from`, field averaging starts there.

    The solver re-reads it while running (`runTimeModifiable`), which is how a run
    turns on averaging or is stopped without a restart. `write_every` writes the
    fields every so many iterations (a long run's restart files, the last two
    kept); otherwise only at the end.
    """
    foam_file(
        plan.case_dir / "system/controlDict",
        "dictionary",
        _control(plan, average_from, end_time, write_every),
    )


def _control(
    plan: CasePlan,
    average_from: int | None,
    end_time: int | None,
    write_every: int | None = None,
) -> dict:
    surface = {
        "type": "surfaceFieldValue",
        "libs": ("fieldFunctionObjects",),
        "writeControl": "timeStep",
        "writeInterval": 10,
        "log": False,
        "writeFields": False,
        "regionType": "patch",
    }
    return {
        "application": SOLVER,
        "startFrom": "latestTime",
        "startTime": 0,
        "stopAt": "endTime",
        "endTime": end_time or plan.max_iterations,
        "deltaT": 1,
        "writeControl": "timeStep",
        "writeInterval": write_every or end_time or plan.max_iterations,
        "purgeWrite": 2 if write_every else 1,
        "writeFormat": "ascii",
        "writePrecision": 7,
        "writeCompression": "off",
        "timeFormat": "general",
        "runTimeModifiable": True,
        "functions": {
            # Flow-weighted temperature over every return patch together. Patches
            # are listed by name: in v2512 a list of only regexes isn't accepted.
            "outletT": surface
            | {
                "names": tuple(plan.return_patches()),
                "operation": "weightedAverage",
                "weightField": "phi",
                "fields": ("T",),
            },
            "outletAir": surface
            | {
                "names": tuple(plan.return_patches()),
                "operation": "weightedAverage",
                "weightField": "phi",
                "fields": ("co2",),
            },
            "supplyFlow": surface
            | {
                "names": tuple(plan.supply_patches()),
                "operation": "sum",
                "fields": ("phi",),
            },
            "returnFlow": surface
            | {
                "names": tuple(plan.return_patches()),
                "operation": "sum",
                "fields": ("phi",),
            },
            **{
                f"door_{shape.index}_{operation}": surface
                | {
                    "regionType": "faceZone",
                    "name": f"door_{shape.index}",
                    "operation": operation,
                    "fields": ("phi",),
                }
                for shape in plan.baffles()
                for operation in ("sum", "sumMag")
            },
            **{
                f"opening_{shape.index}_{operation}": surface
                | {
                    "names": (shape.patch,),
                    "operation": operation,
                    **({"weightField": "phi"} if field == "T" else {}),
                    "fields": (field,),
                }
                for shape in plan.openings
                for operation, field in (
                    ("sum", "phi"),
                    ("sumMag", "phi"),
                    ("weightedSum", "T"),
                )
            },
            **{
                f"air_{zone.name}": {
                    "type": "volFieldValue",
                    "libs": ("fieldFunctionObjects",),
                    "writeControl": "timeStep",
                    "writeInterval": 10,
                    "log": False,
                    "writeFields": False,
                    "regionType": "cellZone",
                    "name": zone.name,
                    "operation": "volAverage",
                    "fields": ("T",),
                }
                for zone in plan.selection.envelope
            },
            "monitors": {
                "type": "probes",
                "libs": ("sampling",),
                "writeControl": "timeStep",
                "writeInterval": 10,
                "fields": ("T", "U"),
                "fixedLocations": True,
                "interpolationScheme": "cell",
                "log": False,
                "probeLocations": plan.monitor_points_cached,
            },
            "yPlus": {
                "type": "yPlus",
                "libs": ("fieldFunctionObjects",),
                "writeControl": "writeTime",
                "log": False,
            },
            "average": {
                "type": "fieldAverage",
                "libs": ("fieldFunctionObjects",),
                "writeControl": "writeTime",
                "timeStart": average_from if average_from is not None else NEVER,
                "fields": [
                    f"{name} {{ mean on; prime2Mean off; base time; }}"
                    for name in ("T", "U")
                ],
            },
            # Every air cell (or every n-th per axis in big rooms) for the 3D replay.
            "volume": {
                "type": "probes",
                "libs": ("sampling",),
                "writeControl": "timeStep",
                "writeInterval": plan.snapshot_every,
                "fields": ("T", "U"),
                "fixedLocations": True,
                "interpolationScheme": "cell",
                "log": False,
                "probeLocations": [
                    tuple(round(float(c), 6) for c in point)
                    for point in plan.grid.centres()[plan.volume_sampling.labels]
                ],
            },
            **scalar_functions(plan),
            "slices": {
                "type": "probes",
                "libs": ("sampling",),
                "writeControl": "timeStep",
                "writeInterval": plan.snapshot_every,
                "fields": ("T", "U"),
                "fixedLocations": True,
                "interpolationScheme": "cell",
                "log": False,
                "probeLocations": [
                    tuple(round(float(c), 6) for c in point)
                    for point in plan.grid.centres()[
                        layer_cells(plan.grid, plan.room, plan.selection.fluid)
                    ]
                ],
            },
        },
    }


SECOND_ORDER_AFTER_ITERATIONS = 500
"""k and epsilon switch from upwind to limitedLinear here, once the flow has formed."""


def write_schemes(plan: CasePlan, second_order_turbulence: bool) -> None:
    """Write `system/fvSchemes`; k and epsilon upwind at first, then second order."""
    foam_file(
        plan.case_dir / "system/fvSchemes",
        "dictionary",
        _schemes(second_order_turbulence),
    )


def _schemes(second_order_turbulence: bool = False) -> dict:
    turbulence = (
        "bounded Gauss limitedLinear 1"
        if second_order_turbulence
        else "bounded Gauss upwind"
    )
    return {
        "ddtSchemes": {"default": "steadyState"},
        "gradSchemes": {"default": "Gauss linear"},
        "divSchemes": {
            "default": "none",
            "div(phi,U)": "bounded Gauss linearUpwind grad(U)",
            "div(phi,T)": "bounded Gauss limitedLinear 1",
            "div(phi,k)": turbulence,
            "div(phi,epsilon)": turbulence,
            "div((nuEff*dev2(T(grad(U)))))": "Gauss linear",
        },
        "laplacianSchemes": {"default": "Gauss linear corrected"},
        "interpolationSchemes": {"default": "linear"},
        "snGradSchemes": {"default": "corrected"},
    }


def write_solution(plan: CasePlan, after_ramp: bool) -> None:
    """Write `system/fvSolution`: low relaxation during the ramp, higher after."""
    foam_file(plan.case_dir / "system/fvSolution", "dictionary", _solution(after_ramp))


def _solution(after_ramp: bool) -> dict:
    relax = RELAX_AFTER if after_ramp else RELAX_RAMP
    return {
        "solvers": {
            "p_rgh": {
                "solver": "GAMG",
                "smoother": "DIC",
                "tolerance": 1e-7,
                "relTol": 0.01,
            },
            '"(U|k|epsilon|co2|age|h2o)"': {
                "solver": "smoothSolver",
                "smoother": "symGaussSeidel",
                "tolerance": 1e-8,
                "relTol": 0.1,
            },
            # Temperature is solved tighter: in rooms that keep oscillating, loosely
            # solved iterations don't conserve heat, and the averaged result shows it.
            "T": {
                "solver": "smoothSolver",
                "smoother": "symGaussSeidel",
                "tolerance": 1e-9,
                "relTol": 0.01,
                # An isothermal room's T residual is already tiny and can't fall a
                # hundredfold: without a cap, each iteration took 1,000 sweeps.
                "maxIter": 50,
            },
        },
        "SIMPLE": {
            "momentumPredictor": after_ramp,
            "consistent": True,
            "nNonOrthogonalCorrectors": 0,
            "pRefCell": 0,
            "pRefValue": 0,
            "residualControl": {
                "p_rgh": 1e-3,
                "U": 1e-4,
                "T": 1e-5,
                '"(k|epsilon)"': 1e-4,
            },
        },
        "relaxationFactors": {
            "fields": {"p_rgh": relax["p_rgh"]},
            "equations": {
                "U": relax["U"],
                "T": relax["T"],
                '"(k|epsilon)"': relax["turbulence"],
            },
        },
    }


def _block_mesh(grid: MeshGrid) -> dict:
    (x0, y0, z0), (x1, y1, z1) = grid.origin, grid.corner()
    vertices = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    return {
        "scale": 1,
        "vertices": vertices,
        "blocks": [
            f"hex (0 1 2 3 4 5 6 7) {_inline(grid.counts)} simpleGrading (1 1 1)"
        ],
        "boundary": [
            "floor { type wall; faces ((0 3 2 1)); }",
            "ceiling { type wall; faces ((4 5 6 7)); }",
            "walls { type wall; faces ((0 1 5 4) (1 2 6 5) (2 3 7 6) (3 0 4 7)); }",
        ],
    }


def _face_sets(plan: CasePlan) -> dict:
    actions: list[dict] = []
    patches = "(" + " ".join(WALL_PATCHES) + ")"

    def opening(name: str, item: Placed) -> None:
        low, high = _face_box(item, plan.grid)
        actions.append(
            {
                "name": name,
                "type": "faceSet",
                "action": "new",
                "source": "patchToFace",
                "patches": patches,
            }
        )
        actions.append(
            {
                "name": name,
                "type": "faceSet",
                "action": "subset",
                "source": "boxToFace",
                "box": f"{_inline(low)} {_inline(high)}",
            }
        )

    for name, supply in zip(plan.supply_patches(), plan.room.supplies, strict=True):
        opening(name, supply)
    for name, grille in zip(plan.return_patches(), plan.room.returns, strict=True):
        opening(name, grille)
    for body in plan.bodies():
        for name, box in (
            (body.jet_patch, body.jet_box),
            (body.intake_patch, body.intake_box),
        ):
            actions.append(
                {
                    "name": name,
                    "type": "faceSet",
                    "action": "new",
                    "source": "patchToFace",
                    "patches": patches,
                }
            )
            actions.append(
                {
                    "name": name,
                    "type": "faceSet",
                    "action": "subset",
                    "source": "boxToFace",
                    "box": f"{_inline(box[0])} {_inline(box[1])}",
                }
            )
    for shape in plan.openings:
        actions.extend(_opening_sets(plan, shape, patches))
    for index, partition in enumerate(plan.room.partitions):
        actions.extend(_partition_sets(plan, index, partition))
    if plan.room.periodic:
        (x0, y0, z0), (x1, y1, z1) = plan.grid.origin, plan.grid.corner()
        for name, x in zip(CYCLIC_PATCHES, (x0, x1), strict=True):
            low = (x - TOLERANCE_M, y0 - TOLERANCE_M, z0 - TOLERANCE_M)
            high = (x + TOLERANCE_M, y1 + TOLERANCE_M, z1 + TOLERANCE_M)
            actions += [
                {
                    "name": name,
                    "type": "faceSet",
                    "action": "new",
                    "source": "patchToFace",
                    "patches": patches,
                },
                {
                    "name": name,
                    "type": "faceSet",
                    "action": "subset",
                    "source": "boxToFace",
                    "box": f"{_inline(low)} {_inline(high)}",
                },
            ]
    return {"actions": actions}


def _partition_sets(plan: CasePlan, index: int, partition: Partition) -> list[dict]:
    """Return a partition's face zone: its plane, less its gaps.

    The faces are taken on the grid line nearest the partition's plane, so a
    plane the grid moved slightly still gets its wall.
    """
    across = 1 if partition.along_x() else 0
    along = 1 - across
    lines = plan.grid.lines(across)
    plane = float(lines[np.argmin(np.abs(lines - partition.start[across]))])
    bottom, top = partition.z_m or (0.0, plan.room.height_m)
    low = [0.0, 0.0, bottom - TOLERANCE_M]
    high = [0.0, 0.0, top + TOLERANCE_M]
    low[across], high[across] = plane - TOLERANCE_M, plane + TOLERANCE_M
    ends = sorted((partition.start[along], partition.end[along]))
    low[along], high[along] = ends[0] - TOLERANCE_M, ends[1] + TOLERANCE_M
    name = f"baffle_p{index}"
    normal = [0.0, 0.0, 0.0]
    normal[across] = 1.0
    actions = [
        {
            "name": name,
            "type": "faceSet",
            "action": "new",
            "source": "boxToFace",
            "box": f"{_inline(tuple(low))} {_inline(tuple(high))}",
        }
    ]
    for gap in partition.gaps:
        g_low = [
            c - z / 2 - TOLERANCE_M for c, z in zip(gap.centre, gap.size, strict=True)
        ]
        g_high = [
            c + z / 2 + TOLERANCE_M for c, z in zip(gap.centre, gap.size, strict=True)
        ]
        g_low[across], g_high[across] = low[across], high[across]
        actions.append(
            {
                "name": name,
                "type": "faceSet",
                "action": "subtract",
                "source": "boxToFace",
                "box": f"{_inline(tuple(g_low))} {_inline(tuple(g_high))}",
            }
        )
    actions.append(
        {
            "name": name,
            "type": "faceZoneSet",
            "action": "new",
            "source": "setAndNormalToFaceZone",
            "faceSet": name,
            "normal": tuple(normal),
        }
    )
    return actions


TOLERANCE_M = 1e-4


def _opening_sets(plan: CasePlan, shape: OpeningGeometry, patches: str) -> list[dict]:
    """Return the face sets for an opening: its patch and, for O2, its baffle.

    O1: the wall faces on the opening. O2: the buffer's far and side faces
    become the patch (its top is wall), and the wall faces beside the door
    inside the buffer (internal faces, since there is air on both sides)
    become a baffle.
    """
    across = 0 if abs(shape.outward[0]) > abs(shape.outward[1]) else 1
    wall = shape.low[across]
    low = [v - TOLERANCE_M for v in shape.low]
    high = [v + TOLERANCE_M for v in shape.high]
    door = f"{_inline(tuple(low))} {_inline(tuple(high))}"
    if shape.buffer_low is None or shape.buffer_high is None:
        return [
            {
                "name": shape.patch,
                "type": "faceSet",
                "action": "new",
                "source": "patchToFace",
                "patches": patches,
            },
            {
                "name": shape.patch,
                "type": "faceSet",
                "action": "subset",
                "source": "boxToFace",
                "box": door,
            },
        ]
    outer_low = [v - TOLERANCE_M for v in shape.buffer_low]
    outer_high = [v + TOLERANCE_M for v in shape.buffer_high]
    outer_low[2] = TOLERANCE_M  # not the ground
    # Nor the top: a wall there. A cell open on three faces at the top corners
    # (far side, end side and top) drew air in at 190 m/s by iteration 7 in the
    # arrival hall (PR 14); the vertical sides alone carry the exchange.
    outer_high[2] = shape.buffer_high[2] - TOLERANCE_M
    if shape.outward[across] > 0:
        outer_low[across] = wall + TOLERANCE_M  # not the building's wall
    else:
        outer_high[across] = wall - TOLERANCE_M
    strip_low = [v - TOLERANCE_M for v in shape.buffer_low]
    strip_high = [v + TOLERANCE_M for v in shape.buffer_high]
    strip_low[across], strip_high[across] = wall - TOLERANCE_M, wall + TOLERANCE_M
    baffle = f"baffle_{shape.index}"
    normal = [0.0, 0.0, 0.0]
    normal[across] = float(np.sign(shape.outward[across]))
    door_zone = f"door_{shape.index}"
    return [
        # The door plane itself, to measure the flow through it (positive outward).
        {
            "name": door_zone,
            "type": "faceSet",
            "action": "new",
            "source": "boxToFace",
            "box": door,
        },
        {
            "name": door_zone,
            "type": "faceZoneSet",
            "action": "new",
            "source": "setAndNormalToFaceZone",
            "faceSet": door_zone,
            "normal": tuple(normal),
        },
        {
            "name": shape.patch,
            "type": "faceSet",
            "action": "new",
            "source": "patchToFace",
            "patches": "(walls ceiling)",
        },
        {
            "name": shape.patch,
            "type": "faceSet",
            "action": "subset",
            "source": "boxToFace",
            "box": f"{_inline(tuple(outer_low))} {_inline(tuple(outer_high))}",
        },
        {
            "name": baffle,
            "type": "faceSet",
            "action": "new",
            "source": "boxToFace",
            "box": f"{_inline(tuple(strip_low))} {_inline(tuple(strip_high))}",
        },
        {
            "name": baffle,
            "type": "faceSet",
            "action": "subtract",
            "source": "boxToFace",
            "box": door,
        },
        {
            "name": baffle,
            "type": "faceZoneSet",
            "action": "new",
            "source": "setAndNormalToFaceZone",
            "faceSet": baffle,
            "normal": tuple(normal),
        },
    ]


def _create_baffles(plan: CasePlan) -> dict:
    """Return `createBafflesDict`: walls inside the mesh, both sides.

    The wall beside each O2 door, and each partition (`baffle_p<n>`).
    """
    names = [f"baffle_{shape.index}" for shape in plan.baffles()]
    names += [f"baffle_p{index}" for index in range(len(plan.room.partitions))]
    return {
        "internalFacesOnly": True,
        "baffles": {
            name: {
                "type": "faceZone",
                "zoneName": name,
                "patches": {
                    "master": {"name": f"{name}_out", "type": "wall"},
                    "slave": {"name": f"{name}_in", "type": "wall"},
                },
            }
            for name in names
        },
    }


def _create_patches(plan: CasePlan) -> dict:
    names = [
        *plan.supply_patches(),
        *plan.return_patches(),
        *plan.body_patches(),
        *plan.opening_patches(),
    ]
    cyclic = []
    if plan.room.periodic:
        length = plan.grid.corner()[0] - plan.grid.origin[0]
        for name, other, sign in (
            (CYCLIC_PATCHES[0], CYCLIC_PATCHES[1], 1),
            (CYCLIC_PATCHES[1], CYCLIC_PATCHES[0], -1),
        ):
            cyclic.append(
                {
                    "name": name,
                    "patchInfo": {
                        "type": "cyclic",
                        "neighbourPatch": other,
                        "transform": "translational",
                        "separationVector": (round(sign * length, 9), 0, 0),
                    },
                    "constructFrom": "set",
                    "set": name,
                }
            )
    return {
        "pointSync": False,
        "patches": [
            *[
                {
                    "name": name,
                    "patchInfo": {"type": "patch"},
                    "constructFrom": "set",
                    "set": name,
                }
                for name in names
            ],
            *cyclic,
        ],
    }


def _transport(plan: CasePlan) -> dict:
    return {
        "transportModel": "Newtonian",
        "nu": float(f"{plan.loads.air.nu_m2_s:.6g}"),
        "beta": float(f"{plan.loads.air.beta_1_k:.6g}"),
        "TRef": round(plan.zone.room_c + KELVIN, 3),
        "Pr": AIR_PRANDTL,
        "Prt": TURBULENT_PRANDTL,
    }


def _device_zones(plan: CasePlan) -> list:
    devices = plan.selection.devices
    return [*devices.momentum, *devices.velocity] if devices else []


SPEED_LIMIT_M_S = 30


def _sources(plan: CasePlan) -> dict:
    # Buoyancy production of k and epsilon, which OpenFOAM's k-epsilon models omit;
    # `rhok` is the Boussinesq solver's density field [OF-bTS].
    sources: dict[str, dict] = {
        # A guard for the first iterations, far above any real speed in a room
        # (jets reach about 15 m/s): the edges of a big open side drew air in at
        # 1e7 m/s by iteration 13 in a terminal drill-down (PR 14). It stops
        # acting once the flow forms; the summary reports the cells it still caps.
        "limitVelocity": {
            "type": "limitVelocity",
            "selectionMode": "all",
            "U": "U",
            "max": SPEED_LIMIT_M_S,
        },
        "buoyancyTurbSource": {
            "type": "buoyancyTurbSource",
            "selectionMode": "all",
            "rho": "rhok",
        },
    }
    rho_cp = plan.loads.air.rho_cp
    for zone in plan.selection.envelope:
        # Q = U A (T_out - T): explicit U A T_out, implicit -U A, over rho cp.
        explicit = zone.ua_w_k * (zone.outdoor_c + KELVIN) / rho_cp
        implicit = -zone.ua_w_k / rho_cp
        sources[zone.name] = {
            "type": "scalarSemiImplicitSource",
            "selectionMode": "cellZone",
            "cellZone": zone.name,
            "volumeMode": "absolute",
            "sources": {
                "T": {
                    "explicit": _ramp(explicit),
                    "implicit": _ramp(implicit),
                }
            },
        }
    for zone in [*plan.selection.heat, *plan.selection.surfaces]:
        kelvin_m3_s = zone.watts / plan.loads.air.rho_cp
        ramp = f"table ((0 0) ({HEAT_RAMP_ITERATIONS} {kelvin_m3_s:.8g}))"
        sources[zone.name] = {
            "type": "scalarSemiImplicitSource",
            "selectionMode": "cellZone",
            "cellZone": zone.name,
            "volumeMode": "absolute",
            "sources": {
                "T": {
                    "explicit": ramp,
                    "implicit": 0,
                }
            },
        }
    devices = plan.selection.devices
    for zone in devices.momentum if devices else []:
        # Momentum per unit mass: the force in newtons over rho (part 04), ramped in
        # with the heat sources so the flow can start moving first.
        value = tuple(round(f / AIR_DENSITY_KG_M3, 10) for f in zone.force_n)
        sources[zone.name] = {
            "type": "vectorSemiImplicitSource",
            "selectionMode": "cellZone",
            "cellZone": zone.name,
            "volumeMode": "absolute",
            "sources": {
                "U": {
                    "explicit": "table ((0 (0 0 0)) "
                    f"({HEAT_RAMP_ITERATIONS} {_inline(value)}))",
                    "implicit": 0,
                }
            },
        }
    for zone in devices.velocity if devices else []:
        sources[zone.name] = {
            "type": "vectorFixedValueConstraint",
            "selectionMode": "cellZone",
            "cellZone": zone.name,
            "fieldValues": {"U": zone.velocity},
        }
    for zone in plan.selection.fans:
        # Holding the zone at the velocity that carries the fan's rated flow keeps
        # the flow right at any cell size. A momentum source instead diverges when
        # a small fan's thrust lands on a few coarse cells.
        sources[zone.name] = {
            "type": "vectorFixedValueConstraint",
            "selectionMode": "cellZone",
            "cellZone": zone.name,
            "fieldValues": {"U": zone.velocity},
        }
    for zone in plan.selection.porosity:
        # Drag on horizontal flow only: people are tall and narrow.
        f = round(zone.forchheimer_1_m, 6)
        sources[zone.name] = {
            "type": "explicitPorositySource",
            "explicitPorositySourceCoeffs": {
                "selectionMode": "cellZone",
                "cellZone": zone.name,
                "type": "DarcyForchheimer",
                "DarcyForchheimerCoeffs": {
                    "d": (0, 0, 0),
                    "f": (f, f, 0),
                    "coordinateSystem": {
                        "type": "cartesian",
                        "origin": (0, 0, 0),
                        "rotation": {
                            "type": "axes",
                            "e1": (1, 0, 0),
                            "e2": (0, 1, 0),
                        },
                    },
                },
            },
        }
    return sources


def mixing_length_m(size: tuple[float, float, float]) -> float:
    """Return an inlet's turbulent mixing length: 0.1 of its hydraulic diameter.

    [Nielsen90] scales it with the slot or neck; a 600 by 600 mm face gives 6 cm.
    """
    a, b = sorted(size, reverse=True)[:2]
    if b <= 0:
        return 0.1 * a
    return 0.1 * 4 * a * b / (2 * (a + b))


def _ramp(value: float) -> str:
    """Return a table that ramps a source from 0 over the heat ramp."""
    return f"table ((0 0) ({HEAT_RAMP_ITERATIONS} {value:.8g}))"


def _face_box(item: Placed, grid: MeshGrid) -> tuple[tuple, tuple]:
    """Return the box whose face centres make an item's patch.

    Across the wall the box is grown by a quarter cell only: half a cell would
    reach the first row of faces on a ceiling or floor beside it, which would
    then blow (or draw) at right angles to the grille.
    """
    low, high = (list(b) for b in item.bounds())
    normal = int(np.argmin([hi - lo for lo, hi in zip(low, high, strict=True)]))
    for axis in range(3):
        spacing = grid.local_size(axis, (low[axis] + high[axis]) / 2)
        if high[axis] - low[axis] < spacing:
            middle = (low[axis] + high[axis]) / 2
            grow = 0.25 if axis == normal else 0.51
            low[axis] = middle - grow * spacing
            high[axis] = middle + grow * spacing
    return tuple(low), tuple(high)


def _cell_set(folder: Path, name: str, labels: NDArray[np.int64]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    header = (
        "FoamFile\n{\n    version 2.0;\n    format ascii;\n    class cellSet;\n"
        f'    location "constant/polyMesh/sets";\n    object {name};\n}}\n\n'
    )
    body = f"{len(labels)}\n(\n" + "\n".join(map(str, labels.tolist())) + "\n)\n"
    (folder / name).write_text(header + body)


def _inline(values: tuple) -> str:
    parts = (f"{v:.8g}" if isinstance(v, float) else str(v) for v in values)
    return "(" + " ".join(parts) + ")"
