# 2. Solver

`resources/simulation/simulation/case/` turns a `RoomScene` into results with OpenFOAM. It runs as
a subprocess of the app, or from the command line:

```bash
uv run python -m simulation.case scenes/reference_room.json --mesh coarse
```

## Stages

`run_simulation.py` runs these in order. It writes `runs/<id>/status.json` (`stage`, `progress`,
`error`) at each stage, and every 10 s while solving.

| Stage | Module | What it does |
| --- | --- | --- |
| Write case | `write_case.py` | Writes the OpenFOAM case into `runs/<id>/case/` from `templates/` |
| Mesh | `run_mesh.py` | `blockMesh` → `snappyHexMesh -parallel` → `checkMesh`; stops on a failed mesh check |
| Solve | `run_solver.py` | `decomposePar`, `mpirun -np N buoyantBoussinesqSimpleFoam -parallel`, `reconstructPar`; N = CPU count |
| Sample | `sample_slices.py` | OpenFOAM `surfaces` at 0.6, 1.2, 1.8 and 2.5 m, resampled to a 10 cm grid of T, U and wall temperatures |
| Comfort | `score_slices.py` | `room_comfort` on every slice cell; radiant temperature = area-weighted mean wall temperature |
| Summarise | `summarise_results.py` | Writes `summary.json` (below) and `slices.json.gz` |

On failure the status becomes `failed`, and `error` holds the last 2 KB of the step's log. The logs
stay in `runs/<id>/logs/`.

## Case builder

| Scene item | OpenFOAM |
| --- | --- |
| Footprint, height | Background box in `blockMeshDict`; walls from an STL of the extruded footprint |
| Obstacles, people | STL boxes (people 0.4 × 0.3 × 1.2 m seated, 1.7 m standing) as wall patches |
| Supply | `flowRateInletVelocity`, `volumetricFlowRate` from `flow_m3_h`, fixed `T` |
| Return | `fixedValue` pressure, `inletOutlet` T |
| Fan (on) | Intake patch `flowRateOutletVelocity` and outlet patch `flowRateInletVelocity` at the same flow; outlet T mapped from the intake |
| Fan (off) | Both patches as walls |
| People, lights, equipment | `externalWallHeatFluxTemperature` with `Q` in W |
| Walls | Internal: `zeroGradient` T. External: `externalWallHeatFluxTemperature`, `Ta = outdoor_c`, `h` from the U-value |
| Turbulence | `RNGkEpsilon` with wall functions |
| Buoyancy | Boussinesq, `beta = 3.4e-3 1/K`, `TRef = supply_c` |

The mesh presets are in `case/constants.py` (decision 9):

| Preset | Occupied zone and devices | Elsewhere | Reference room cells (expected) |
| --- | --- | --- | --- |
| `coarse` | 12 cm | 24 cm | ~150k |
| `fine` | 5 cm | 10 cm | ~1.3M |

**Convergence:**

- Residuals for p_rgh, U and T fall below 1e-4.
- Mean T and speed at 1.2 m change by less than 0.5% over 200 iterations.
- Hard stop at 1,500 iterations (`coarse`) or 4,000 iterations (`fine`).

A run that hits the stop is kept, with `converged: false`.

## `summary.json`

```json
{
  "converged": true, "iterations": 2140, "cells": 1310000, "runtime_s": 1850, "mesh": "fine",
  "heights": {
    "1.2": {"air_c": {"min": 17.1, "mean": 19.4, "max": 23.8},
             "speed_m_s": {"max": 1.08},
             "pmv": {"min": -0.99, "mean": -0.6}, "pmv_adjusted": {"min": -1.4, "mean": -0.8},
             "area_pct_pmv_within_0_5": 41, "area_pct_pmv_within_1": 100}
  },
  "exhaust_c": 19.8, "energy_balance_error_pct": 1.2
}
```

The numbers are illustrative. `energy_balance_error_pct` compares the heat the CFD removes with the
scene's gains. Above 5%, the page marks the run as suspect.

## Tests

- `tests/case/test_write_case.py`: a small scene writes the expected patches. Snapshot `0/U`,
  `0/T` and `snappyHexMeshDict`. A fan that is off becomes a wall.
- `tests/case/test_run_mesh.py` and `test_run_solver.py`: the command lines are right, and a
  non-zero exit raises with the log tail. The subprocess is mocked.
- `tests/case/test_sample_slices.py`, `test_score_slices.py` and `test_summarise_results.py`: run
  on a small saved `postProcessing/` fixture.
- `tests/case/test_run_simulation.py`: the stage order and the failure status.
- `test_tiny_room_solves` is marked `openfoam` and runs only inside the image. It solves a sealed
  2 × 2 × 2.5 m box with one supply, one return and 500 W, and checks the exhaust is within 1% of
  `15 + 500 / (ṁ·cp)`.

## Measured

Nothing measured yet. Fill in from [05](05-validation.md):

- `coarse` and `fine` cell counts.
- Runtime on the laptop and on `c7i.4xlarge`.
- Peak memory.
