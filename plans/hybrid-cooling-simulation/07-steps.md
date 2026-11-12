# 7. Watching a run in steps

Added on 2026-11-12. Two ways to see a simulation as it runs, both on the page:

1. **Pipeline steps.** A stepper over the viewer, with one step per stage of the method:
   room and loads, grid, air cells and source zones, mesh and openings, solve, comfort. Each step
   shows that stage's picture and numbers. While a run is going, the stepper marks the stage it is
   in and how long each took.
2. **Solver iterations.** Snapshots of temperature and air speed on every slice, every N
   iterations, with a slider and play button. While a run is going, the view follows the latest
   snapshot. A chart shows the outlet temperature settling, against the estimate, with the energy
   balance.

## The change

| File | Change |
| --- | --- |
| `simulation/case/slice_layers.py` (new) | `slice_layers(plan)`: the grid layers for each slice height and the section, shared by the final results, the snapshots and the mesh preview |
| `simulation/case/mesh_preview.py` (new) | `write_mesh_preview(plan, run_dir, patch_faces)`: `mesh.json.gz` with each slice's cell kinds (removed, air, people, lights, equipment, fan, wall), cell counts, source zones and, after meshing, patch face counts |
| `simulation/case/snapshots.py` (new) | `probe_locations(plan)`; `capture_snapshots(...)` reads new rows of the probe files and writes `snapshots/<iteration>.json.gz` and `snapshots/index.json`; `write_history(...)` writes `history.json` (outlet temperature and energy balance by iteration) |
| `simulation/case/write_case.py` | A `slices` probes function object at the slice cells, every `snapshot_every` iterations (`max(50, max_iterations // 40)`) |
| `simulation/case/run_simulation.py` | Stage timing; mesh preview before and after meshing; snapshots and history on every poll |
| `simulation/runs.py` | `RunStatus.stages`: name, start and finish per stage |
| `main.py` | `GET /api/runs/{id}/mesh`, `/history`, `/snapshots`, `/snapshots/{iteration}` |
| `index.html` | **Watch** on running runs; the stepper; snapshot slider, play and follow; settling chart (canvas) |

Snapshots hold temperature and air speed only. Comfort needs the radiant temperature from the
final field, and the ASHRAE cooling effect takes about a second per 20,000 cells, so PMV is scored
once, on the final result.

## Cost

A coarse office run writes about 40 snapshots of about 30 KB each. A fine gate-holdroom run probes
about 180,000 cells, so its probe files grow by a few MB per snapshot; still small next to the case.

## Tests

- `tests/case/test_slice_layers.py`, `test_mesh_preview.py`, `test_snapshots.py`: layers per
  height, kind codes, probe row parsing (scalar and vector), snapshot and history files.
- `tests/case/test_write_case.py`: the probes function object and its locations.
- `tests/test_main.py`: the four new routes.
- The OpenFOAM smoke test checks that snapshots appear.

## Docs

`README.md` gains **Watch a run in steps**; `how-it-works.md` links each step to its section.
