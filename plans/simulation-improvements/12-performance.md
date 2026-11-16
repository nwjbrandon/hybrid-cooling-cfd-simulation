# 12. Performance

Runs must stay fast as the physics grows (graded grids, bodies, scalars) and the rooms grow (a
departure hall, a whole terminal). The rule for every change here: measure first, change one
thing, and keep the energy balance, the validation results ([10](10-validation.md)) and the
replay ([11](11-replay.md)) unchanged.

**Why this changes:** C60 to C67, C75 and C76 in the [README](README.md#changes-and-the-findings-behind-them).

## 1. Measure

| What | How |
| --- | --- |
| Time per stage | Already in `RunStatus.stages`; add to `summary.json` |
| Time per iteration, iterations to settle | From the solver log and `history.json` |
| Where solver time goes | OpenFOAM `-profiling` (`profiling` in `controlDict`): p_rgh solve vs U, T, k, ε |
| Post-processing | Python `cProfile` on `summarise` |
| Scaling | Office, holdroom, departure hall at 1, 2, 4, 8, 16, 32, 64 ranks on the instance types in [13](13-rollout.md) |

Record a baseline table in `how-it-works.md` before any change.

## 2. Fewer iterations

| Change | Expected gain | Notes |
| --- | --- | --- |
| SIMPLEC with higher relaxation (p_rgh 0.7, U 0.5) after the ramp | 2–3× fewer iterations | Also a correctness fix: heavy under-relaxation can fake convergence [ChenSrebric02]; see [02](02-mesh-and-solver.md) |
| Relaxation schedule: low for the 300-iteration ramp, then raised | Keeps today's start-up stability | `relaxationFactors` as `Function1` tables of iteration *(to verify in v2512)* |
| Warm start from the instant estimate (done for T) | — | Add a hydrostatic p_rgh initial field |
| Warm start from a previous run of the same room and mesh (scenario change) | Large; often 2–5× | `mapFields -consistent`; replay names the source run ([11](11-replay.md)) |
| Mesh sequencing: solve coarse, map to medium, then fine | Large for fine runs | `mapFields` between graded grids |
| Settled test that stops when done ([02](02-mesh-and-solver.md)) | Fewer wasted iterations | Today 5 of 6 validation runs settle; the medium office hit its cap (how-it-works.md) |

## 3. Cheaper iterations

| Change | Expected gain | Notes |
| --- | --- | --- |
| Fewer cells where they don't matter (graded grid, coarse roof space) | Proportional to cells | [02](02-mesh-and-solver.md) |
| GAMG tuning for p_rgh: `nCellsInCoarsestLevel`, `agglomerator faceAreaPair`, `mergeLevels`, relTol 0.05 in early iterations | 10–30 % | Measure per room |
| Single or mixed precision OpenFOAM build (`WM_PRECISION_OPTION=SPDP`) | 1.3–1.8× | Check V1–V5 unchanged |
| GPU linear solver for p_rgh (`petsc4Foam` + AmgX, or Ginkgo) | Depends on size; worthwhile only above ~1 M cells | Test on the departure hall; GPU instance cost vs time. Ansys Fluent's native GPU solver shows the direction [IND] |
| Graviton build flags (`-mcpu=neoverse-v1`) | 5–15 % | For `c7g` / `hpc7g` |

## 4. Using the cores

- Ranks from measured scaling, not the fixed one per 2,000 cells; `scotch` decomposition;
  `--bind-to core`; no hyperthreads.
- **Several runs at once** for sweeps ([09](09-design-tools.md)): the queue splits cores between
  runs when the runs are small (strong scaling flattens), instead of one run at a time.

## 5. Input and output

- `writeFormat binary` instead of ascii (today), compression on for kept fields. **`read_fields.py`
  only parses ASCII**, so either run `foamFormatConvert` to ASCII for the fields it reads at the end,
  or teach it binary; add a test with a binary fixture.
- Probe budget ([11](11-replay.md)): at most 20,000 slice points and every air cell up to 250,000 for the volume
  ([17](17-3d-replay.md)) per snapshot, and 60 snapshots; volume files in float16 binary.
- Reuse the mesh when only the scenario changes (hash of room geometry + preset → cached
  `constant/polyMesh` and cell sets).

## 6. Post-processing

The ASHRAE cooling effect takes about 1 s per 20,000 cells, because each cell solves SET by root
finding. RH, met and clo are fixed per run, so:

1. Tabulate CE over (t_a, t_r, v) once per run on a grid (for example 0.25 K × 0.25 K ×
   0.05 m/s over the run's range), with `pythermalcomfort`.
2. Interpolate per cell (`scipy.interpolate.RegularGridInterpolator`).
3. Test: interpolated CE within 0.02 K of direct CE at random points.

Expected 10–100× faster on large rooms. PMV itself is closed-form and vectorised already.
Per-point MRT ([06](06-comfort.md)) is vectorised in numpy (cells × surfaces).

## 7. A fast preview solver (to evaluate)

Impulse-based fluid dynamics, implemented in OpenFOAM, was faster and more accurate than fast fluid
dynamics (FFD) and robust on coarse meshes [Lee26] (C75). Evaluate it as a "preview" mode that
needs no training data, between the instant estimate and full RANS. GPU acceleration of OpenFOAM
itself is reviewed in [Piscaglia23]; a GPU LES tier is in [10](10-validation.md).

## 7b. Instant answers

Not faster CFD, but answers without CFD: the terminal network ([08](08-terminal.md)) and the
surrogate ([09](09-design-tools.md)). Schneider's data-centre tools layer fast reduced models
(capture index, potential flow) ahead of full CFD, but their own validation shows the fast modes
miss peak temperatures and buoyant plumes [IND, VanGilder]. So fast modes are labelled
"indicative" and never used for the checks in [09](09-design-tools.md).

## 8. Memory

Bigger rooms fail on memory before they fail on time: the laptop gives Docker 8 GB, a
`c7g.4xlarge` has 32 GB, an `hpc7g.16xlarge` 128 GB. Today nothing measures or limits memory, so an
oversized run is killed by the kernel with no clear message.

**Measure.**

| What | How |
| --- | --- |
| Peak memory per OpenFOAM stage and rank | `run_simulation.py` samples resident memory of the child processes (`psutil`) every poll; writes `peak_mb` per stage to `status.json` and `summary.json` |
| Python stages (cell selection, post-processing) | `tracemalloc` peak in tests; `psutil` in runs |
| Page | Browser memory with the largest slices open (Chrome task manager), by hand |

Record bytes per cell per stage for the office, holdroom and departure hall in `how-it-works.md`.
As a starting estimate (to confirm by measurement): steady incompressible RANS in OpenFOAM needs
roughly 1–2 GB per million cells; buoyancy, three scalars and `fieldAverage` push it towards the
top of that range.

**Where memory goes today, and the fix.**

| Where | Problem at large scale | Change |
| --- | --- | --- |
| `blockMesh` over the whole bounding box, then `subsetMesh` | An L-shaped room or a terminal meshes a lot of empty box before cutting it away; peak memory is the box, not the room | Build blocks only over the footprint's bounding rectangles per space ([02](02-mesh-and-solver.md) graded grid), or mesh per space and stitch (level C) |
| `select_cells.py` builds centre arrays for every cell of the box (24 bytes per cell plus masks) | 200 M-cell box → several GB in Python | Work per z-layer or per block in chunks; store labels as `int32` |
| `setsToZones`, `topoSet`, `createPatch` serial | Serial tools hold the whole mesh on one process | Run them in parallel after `decomposePar` for facility and level C runs |
| `reconstructPar` and post-processing on one process | Level C fields don't fit on one node | Never reconstruct level C; post-process per processor directory in parallel and write tiles ([08](08-terminal.md)) |
| Per-point MRT: cells × surfaces matrix | 2 M cells × 200 surfaces × 8 bytes ≈ 3 GB | Chunk over cells (e.g. 50,000 at a time); `float32` |
| Full fields read into numpy (`read_fields.py`) | All fields as float64 at once | Read only the fields a step needs, `float32` where precision allows, chunked |
| Probes and snapshots | Unbounded probe count grows memory in the solver and the parser | Probe budget ([11](11-replay.md)) |
| `fieldAverage` | Doubles the stored fields while averaging | Average only T, U, k and the scalars |
| Viewer | Full-resolution slices of a 150 m hall in the browser | Downsampled slices plus tiles ([07](07-facilities.md)) |
| Mixed precision build (section 3) | — | Also roughly halves field memory |

**Guard.** Before a run starts, estimate its peak memory from cells × measured bytes per cell for
that stage and solver set-up, and compare with the memory available to the container (or per
node for a cluster run). Above 80 %, refuse with a message giving the estimate and the options
(coarser preset, more ranks, bigger instance). If a process is still killed for memory, the run's
status says so plainly ("ran out of memory at stage X, peak Y GB") instead of a generic failure.

**Ranks and memory.** Splitting a run across more ranks spreads the mesh but adds per-rank
overhead (about 100–300 MB each, to measure). The rank choice in section 4 uses the measured
memory per rank as well as time, so a run never picks more ranks than fit.

## Targets

| Case | Today | Time target | Peak memory target |
| --- | --- | --- | --- |
| Office, coarse | 2.4 min (8 cores, busy laptop) | < 1 min | < 1 GB |
| Office, fine | not measured | < 15 min on `c7g.4xlarge` | < 4 GB (fits the laptop's 8 GB) |
| Departure hall, facility preset | — | < 2 h on one `hpc7g.16xlarge` | < 64 GB (half the node) |
| Whole terminal, level C | — | < 1–2 days | < 70 % of each node's memory; no single-process step above one node |
| Post-processing, holdroom | ~10 s | < 1 s | < 1 GB |

## Tests

- `test_comfort_table.py`: interpolated CE against direct CE.
- `test_mesh_cache.py`: same geometry hits the cache; changed geometry misses.
- `test_select_cells.py`: chunked selection gives the same labels as unchunked; `tracemalloc`
  peak below a set bound for a 5 M-cell box.
- `test_radiant_field.py`: chunked MRT equals unchunked.
- `test_run_simulation.py`: the memory guard refuses an oversized run; a mocked out-of-memory
  kill produces the plain status message.
- Benchmarks are measurements, not tests: recorded in `how-it-works.md`.
