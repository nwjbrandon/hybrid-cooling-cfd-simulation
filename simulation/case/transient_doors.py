r"""A door opening and closing in time (O3, part 05): air let in per cycle.

Steady runs hold a door open or shut; repeated openings leave a wake a steady
run can't capture [Chahardoli25]. This runs the room with
`buoyantBoussinesqPimpleFoam` (transient) on two meshes with the same cells:
one with the door open (an O2 door with its outdoor buffer) and one where the
door's faces are a wall (a baffle, as beside an O2 door). The run goes in
segments, swapping the mesh each time the door opens or shuts and carrying
every cell's values across, so the door opens and closes at once, like a fast
sliding door, and passes nothing while shut. (A hinged door's swing needs a
moving mesh and is out of scope.)

The plan's switched porous zone was tried first: a momentum sink driven by a
time table pushed the door cells to the speed limit with either sign of its
coefficient, and a velocity constraint and a Darcy zone of 1e9 1/m² left the
door passing what an open door passes (PR 16). Hence the wall.

The room starts at its well-mixed temperature and the buffer at the outdoor
temperature, the door shut while the room settles, then the cycles run. The
exchange is measured row by row up the door plane (each row's net flow, in at
the bottom and out at the top as a door's exchange is) and set against the
per-cycle formula [KielWilson89] (`door_cycle_m3`).

    python -m simulation.case.transient_doors ROOM --door "Main door" \
        --open-s 8 --closed-s 22 --cycles 3 --mesh coarse --case DIR
"""

import argparse
import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from itertools import pairwise
from pathlib import Path

import numpy as np

from simulation.case.foam_format import foam_file
from simulation.case.run_simulation import _mesh, _tool, solver_command
from simulation.case.warm_start import FIELDS, internal_field
from simulation.case.write_case import (
    KELVIN,
    CasePlan,
    _control,
    _schemes,
    _solution,
    plan_case,
    write_fields,
    write_system,
)
from simulation.openings import OpeningGeometry, door_cycle_m3
from simulation.room import Room, Scenario

SOLVER = "buoyantBoussinesqPimpleFoam"
SETTLE_S = 30.0
MAX_COURANT = 1.5
RAMP = re.compile(r"table \(\(0 (?:0|\([^()]*\))\) \(\d+ (\([^()]*\)|[^()\s]+)\)\)")
_INTERNAL = re.compile(
    r"^internalField\b.*?(?=^boundaryField\b)", re.MULTILINE | re.DOTALL
)


@dataclass(frozen=True)
class Cycle:
    """One opening of the door and what came in."""

    number: int
    start_s: float
    in_m3: float
    """Air in through all the doors while open."""
    formula_m3: float
    inside_c: float
    doors: dict[str, float] = field(default_factory=dict)
    """Air in through each door."""


@dataclass(frozen=True)
class DoorCycles:
    """The door's cycles and the run's size."""

    doors: list[str]
    open_s: float
    closed_s: float
    cycles: list[Cycle]
    cells: int
    simulated_s: float


def segments(
    open_s: float, closed_s: float, cycles: int, settle_s: float
) -> list[tuple[float, float, bool]]:
    """Return (start, end, open) for each stretch the door holds one state."""
    found = [(0.0, settle_s, False)]
    for k in range(cycles):
        start = settle_s + k * (open_s + closed_s)
        found.append((start, start + open_s, True))
        found.append((start + open_s, start + open_s + closed_s, False))
    return found


def door_rows(plan: CasePlan, shape: OpeningGeometry) -> list[tuple[list, list]]:
    """Return a thin box on the door plane for each row of cells up the door."""
    across = 0 if abs(shape.outward[0]) > abs(shape.outward[1]) else 1
    lines = plan.grid.lines(2)
    inside = lines[(lines > shape.low[2] - 1e-6) & (lines < shape.high[2] + 1e-6)]
    rows = []
    for bottom, top in pairwise(inside):
        low, high = list(shape.low), list(shape.high)
        low[across] -= 1e-3
        high[across] += 1e-3
        low[2], high[2] = bottom + 1e-4, top - 1e-4
        rows.append((low, high))
    return rows


def run_door_cycles(
    case_dir: Path,
    room: Room,
    scenario: Scenario,
    door: str | list[str],
    open_s: float,
    closed_s: float,
    cycles: int,
    mesh: str = "coarse",
    cores: int = 1,
    settle_s: float = SETTLE_S,
) -> DoorCycles:
    """Run the door's cycles and return what each let in.

    `door` may name several doors that open and shut together (a bus or train
    at a stop).

    Raises:
        ValueError: No open door of that name with a buffer (O2), or the case
            folder isn't empty.
        RuntimeError: The solver failed.
    """
    if case_dir.exists() and any(case_dir.iterdir()):
        raise ValueError(f"{case_dir} isn't empty: give a new folder for the case")
    names = [door] if isinstance(door, str) else list(door)
    scenario = scenario.model_copy(
        update={"door_states": {**scenario.door_states, **dict.fromkeys(names, "open")}}
    )
    plan = plan_case(case_dir, room, scenario, mesh)
    shapes = []
    for name in names:
        shape = next((s for s in plan.openings if s.opening.name == name), None)
        if shape is None or shape.buffer_low is None:
            raise ValueError(f"{name}: needs an O2 door (a meshed buffer outside it)")
        shapes.append(shape)
    write_system(plan, cores)
    patch_faces = _mesh(plan)
    write_fields(plan, patch_faces)
    _start_outside_cold(plan)
    rows = [door_rows(plan, shape) for shape in shapes]
    _row_zones(case_dir, rows, shapes)
    _write_settings(plan)
    templates = {
        name: (case_dir / "0" / name).read_text()
        for name in FIELDS
        if (case_dir / "0" / name).exists()
    }
    meshes = _two_meshes(case_dir, shapes)
    log = case_dir / "log.solver"
    log.write_text("")
    stretches = segments(open_s, closed_s, cycles, settle_s)
    for _, end, opened in stretches:
        _use_mesh(case_dir, meshes[opened], templates)
        _write_control(plan, shapes, end, opened, [len(r) for r in rows])
        _run(case_dir, cores, log)
    return _cycles(plan, shapes, open_s, closed_s, cycles, settle_s, stretches[-1][1])


def _start_outside_cold(plan: CasePlan) -> None:
    """Start the buffer at the outdoor temperature, the room at its estimate."""
    fluid = np.asarray(plan.selection.fluid)
    outside = np.isin(fluid, plan.selection.outside)
    values = np.where(outside, plan.loads.outdoor_c, plan.zone.room_c) + KELVIN
    path = plan.case_dir / "0/T"
    text = path.read_text()
    start = text.index("internalField")
    stop = text.index(";", start)
    body = "\n".join(f"{v:.4f}" for v in values)
    field = f"internalField   nonuniform List<scalar>\n{len(values)}\n(\n{body}\n)"
    path.write_text(text[:start] + field + text[stop:])


def _row_zones(case: Path, rows: list[list], shapes: list[OpeningGeometry]) -> None:
    actions = []
    for d, (door, shape) in enumerate(zip(rows, shapes, strict=True)):
        normal = f"({shape.outward[0]:g} {shape.outward[1]:g} 0)"
        for k, (low, high) in enumerate(door):
            box = f"({' '.join(f'{v:.6g}' for v in low)}) "
            box += f"({' '.join(f'{v:.6g}' for v in high)})"
            name = row_name(d, k)
            actions += [
                {
                    "name": name,
                    "type": "faceSet",
                    "action": "new",
                    "source": "boxToFace",
                    "box": box,
                },
                {
                    "name": name,
                    "type": "faceZoneSet",
                    "action": "new",
                    "source": "setAndNormalToFaceZone",
                    "faceSet": name,
                    "normal": normal,
                },
            ]
    foam_file(case / "system/doorRowsDict", "dictionary", {"actions": actions})
    _tool(case, "topoSet", "-dict", "system/doorRowsDict")


def row_name(door: int, row: int) -> str:
    """Return the face zone of a door's row of cells (the first door keeps PR 16's)."""
    return f"doorRow{row}" if door == 0 else f"door{door}Row{row}"


def _two_meshes(case: Path, shapes: list[OpeningGeometry]) -> dict[bool, Path]:
    """Save the open mesh and make the shut one: the door's faces as a wall."""
    poly = case / "constant/polyMesh"
    opened = case / "constant/polyMesh.open"
    shut = case / "constant/polyMesh.shut"
    shutil.copytree(poly, opened)
    foam_file(
        case / "system/doorShutDict",
        "dictionary",
        {
            "internalFacesOnly": True,
            "baffles": {
                f"doorLeaf{d}": {
                    "type": "faceZone",
                    "zoneName": f"door_{shape.index}",
                    "patches": {
                        "master": {"name": f"baffle_door{d}_out", "type": "wall"},
                        "slave": {"name": f"baffle_door{d}_in", "type": "wall"},
                    },
                }
                for d, shape in enumerate(shapes)
            },
        },
    )
    _tool(case, "createBaffles", "-overwrite", "-dict", "system/doorShutDict")
    shutil.copytree(poly, shut)
    shutil.rmtree(poly)
    shutil.copytree(opened, poly)
    return {True: opened, False: shut}


def _use_mesh(case: Path, mesh: Path, templates: dict[str, str]) -> None:
    """Put a mesh in place and give the latest fields its patches."""
    poly = case / "constant/polyMesh"
    shutil.rmtree(poly)
    shutil.copytree(mesh, poly)
    # The case root's own latest time (reconstructed after a parallel segment),
    # not a processor folder's.
    latest = max(
        (p for p in case.iterdir() if p.is_dir() and _is_time(p.name)),
        key=lambda p: float(p.name),
    )
    for item in latest.iterdir():
        # Face fields belong to the mesh just left; the solver rebuilds them.
        if item.is_file() and item.name not in templates:
            item.unlink()
    for name, template in templates.items():
        path = latest / name
        if not path.exists():
            continue
        found = _INTERNAL.search(template)
        if found is None:
            continue
        block = internal_field(path.read_text(errors="replace"))
        path.write_text(template[: found.start()] + block + template[found.end() :])


def _is_time(name: str) -> bool:
    try:
        float(name)
    except ValueError:
        return False
    return True


def _write_settings(plan: CasePlan) -> None:
    schemes = _schemes(second_order_turbulence=True)
    schemes["ddtSchemes"] = {"default": "Euler"}
    foam_file(plan.case_dir / "system/fvSchemes", "dictionary", schemes)
    solution = _solution(after_ramp=True)
    solvers = solution["solvers"]
    finals = {
        f'"{key.strip(chr(34))}Final"': {**value, "relTol": 0}
        for key, value in solvers.items()
    }
    solution["solvers"] = {**solvers, **finals}
    solution.pop("SIMPLE")
    solution["PIMPLE"] = {
        "momentumPredictor": True,
        "nOuterCorrectors": 2,
        "nCorrectors": 2,
        "nNonOrthogonalCorrectors": 0,
        "pRefCell": 0,
        "pRefValue": 0,
    }
    solution["relaxationFactors"] = {"equations": {'".*"': 1}}
    foam_file(plan.case_dir / "system/fvSolution", "dictionary", solution)
    options = plan.case_dir / "constant/fvOptions"
    # The steady case ramps heat and jets over 300 iterations; time here is
    # seconds, so every source starts at full strength and the room settles.
    options.write_text(RAMP.sub(r"constant \1", options.read_text()))


def _write_control(
    plan: CasePlan,
    shapes: list[OpeningGeometry],
    end: float,
    opened: bool,
    rows: list[int],
) -> None:
    control = _control(plan, None, None)
    control |= {
        "application": SOLVER,
        "startFrom": "latestTime",
        "endTime": end,
        "deltaT": 0.01,
        "writeControl": "runTime",
        "writeInterval": end,
        "purgeWrite": 1,
        "adjustTimeStep": True,
        "maxCo": MAX_COURANT,
        "maxDeltaT": 0.2,
    }
    # The door's own face zone is the wall while shut: nothing to measure.
    control["functions"] = {
        name: entry
        for name, entry in control["functions"].items()
        if not any(name.startswith(f"door_{s.index}_") for s in shapes)
    }
    if opened:
        names = [row_name(d, k) for d, count in enumerate(rows) for k in range(count)]
        for name in names:
            control["functions"][name] = {
                "type": "surfaceFieldValue",
                "libs": ("fieldFunctionObjects",),
                "writeControl": "timeStep",
                "writeInterval": 1,
                "log": False,
                "writeFields": False,
                "regionType": "faceZone",
                "name": name,
                "operation": "sum",
                "fields": ("phi",),
            }
    foam_file(plan.case_dir / "system/controlDict", "dictionary", control)


def _run(case: Path, cores: int, log: Path) -> None:
    if cores > 1:
        # A fresh decomposition each segment: the old one holds the other mesh's
        # face fluxes, which `-force` was seen to leave in place.
        for folder in case.glob("processor*"):
            shutil.rmtree(folder)
        _tool(case, "decomposePar", "-latestTime")
    command = [
        SOLVER if part == "buoyantBoussinesqSimpleFoam" else part
        for part in solver_command(case, cores)
    ]
    with log.open("a") as out:
        result = subprocess.run(
            command, stdout=out, stderr=subprocess.STDOUT, check=False
        )
    if result.returncode != 0:
        tail = log.read_text(errors="replace")[-2000:]
        raise RuntimeError(f"{SOLVER} failed:\n{tail}")
    if cores > 1:
        _tool(case, "reconstructPar", "-latestTime")


def _row_history(folder: Path) -> np.ndarray:
    """Return a row's (time, flow) from every segment's file, in time order.

    A segment that restarts in a folder already written adds a suffixed file
    (`surfaceFieldValue_<time>.dat`) beside the first.
    """
    rows = [
        tuple(float(v) for v in line.split()[:2])
        for path in folder.rglob("surfaceFieldValue*.dat")
        for line in path.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    found = np.array(sorted(rows), dtype=float).reshape(-1, 2)
    return found


def _cycles(
    plan: CasePlan,
    shapes: list[OpeningGeometry],
    open_s: float,
    closed_s: float,
    cycles: int,
    settle_s: float,
    end: float,
) -> DoorCycles:
    case = plan.case_dir
    per_door = []
    for d in range(len(shapes)):
        series = []
        k = 0
        while (case / "postProcessing" / row_name(d, k)).is_dir():
            series.append(_row_history(case / "postProcessing" / row_name(d, k)))
            k += 1
        n = min(len(rows) for rows in series)
        times = series[0][:n, 0]
        # Positive outward: a row bringing air in has a negative net flow.
        per_door.append((times, sum(np.maximum(-rows[:n, 1], 0.0) for rows in series)))
    found = []
    for k in range(cycles):
        start = settle_s + k * (open_s + closed_s)
        doors = {}
        for shape, (times, inflow) in zip(shapes, per_door, strict=True):
            window = (times > start) & (times <= start + open_s)
            volume = float(np.trapezoid(inflow[window], times[window]))
            doors[shape.opening.name] = round(volume, 3)
        formula = sum(
            door_cycle_m3(
                s.opening.width_m(),
                s.opening.height_m(),
                plan.zone.room_c,
                plan.loads.outdoor_c,
                open_s,
                s.opening.kind,
            )
            for s in shapes
        )
        found.append(
            Cycle(
                number=k + 1,
                start_s=start,
                in_m3=round(sum(doors.values()), 3),
                formula_m3=round(formula, 3),
                inside_c=round(plan.zone.room_c, 2),
                doors=doors,
            )
        )
    return DoorCycles(
        doors=[s.opening.name for s in shapes],
        open_s=open_s,
        closed_s=closed_s,
        cycles=found,
        cells=len(plan.selection.fluid),
        simulated_s=end,
    )


def main(argv: list[str] | None = None) -> int:
    """Run a room's door through its cycles and print what each let in."""
    from simulation.room_source import resolve_file
    from simulation.rooms import ROOM_SUFFIXES, find_resolved

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("room")
    parser.add_argument(
        "--door", action="append", required=True, help="Repeat for several doors"
    )
    parser.add_argument("--open-s", type=float, default=8.0)
    parser.add_argument("--closed-s", type=float, default=22.0)
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--mesh", default="coarse")
    parser.add_argument("--cores", type=int, default=1)
    parser.add_argument("--case", type=Path, required=True, help="A new folder")
    args = parser.parse_args(argv)
    path = Path(args.room)
    resolved = (
        resolve_file(path, library=path.parent)
        if path.suffix in ROOM_SUFFIXES
        else find_resolved(args.room)
    )
    result = run_door_cycles(
        args.case,
        resolved.room,
        resolved.scenario,
        args.door,
        args.open_s,
        args.closed_s,
        args.cycles,
        args.mesh,
        args.cores,
    )
    text = json.dumps(asdict(result), indent=2)
    (args.case / "door_cycles.json").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
