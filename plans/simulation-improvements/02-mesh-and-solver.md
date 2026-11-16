# 2. Mesh and solver

The solver set-up is mostly sound: Boussinesq with β = 3.4 × 10⁻³ 1/K, RNG k-ε, the schemes and
the inlet turbulence all hold up against the literature [Zhang07, Chen09, OF-hotRoom]. This part
fixes what doesn't: missing buoyancy production in k-ε, loose convergence, no formal grid study,
how returns share flow, and a grid too coarse for diffusers and bodies.

**Why this changes:** C2 to C9 and C71 in the [README](README.md#changes-and-the-findings-behind-them).

## Audit of today's settings

| Setting (in `case/write_case.py`) | Verdict | Change | Source |
| --- | --- | --- | --- |
| `buoyantBoussinesqSimpleFoam`, β 3.4e-3, TRef = estimate's room T, ν 1.5e-5, Pr 0.71, Prt 0.85 | OK | None | [OF-hotRoom, Zhang07] |
| RNG k-ε | OK, recommended for indoor flows | Keep; **add buoyancy production** | [Zhang07, Wang09] |
| No buoyancy term in k and ε | Missing: OpenFOAM's `RNGkEpsilon` has no G_B, but the RNG evaluated by Zhang et al. did | Add `buoyancyTurbSource` fvOption (it needs a density field; in the Boussinesq solver probably `rho rhok;` *(to verify)*) | [Zhang07, OF-bTS] |
| Wall functions on 10–25 cm cells | Questionable: y+ ≈ 150–400 under jets, 10–30 in still zones (buffer layer) | Keep for adiabatic walls; report y+ histogram; refine where walls carry heat | [Chen21] |
| `alphat` calculated on walls | OK while walls are adiabatic | `alphatJayatillekeWallFunction` once walls carry heat ([03](03-heat-and-envelope.md)) | [OF-hotRoom] |
| `div(phi,U)` linearUpwind, T limitedLinear, k/ε upwind | OK | k/ε to `limitedLinear 1` after 500 iterations | [Zhang07] |
| SIMPLE, momentumPredictor off, p_rgh 0.3 / U 0.3 | Questionable: heavy under-relaxation can fake convergence | SIMPLEC (`consistent yes`), p_rgh 0.7, U 0.5, momentumPredictor on; keep the 300-iteration source ramp | [ChenSrebric02, OF-hotRoom] |
| Inlet I = 5 %, mixing length 0.05 m | OK, low sensitivity | Mixing length = 0.1 × neck or slot size | [Nielsen90, Nielsen92] |
| All returns merged into one `outlet` patch at `p_rgh = 0` (`write_case.py` `_face_sets`, `_create_patches`) | Questionable: buoyancy, not the ducts, decides how the flow splits between grilles | One patch per return (`return_<i>`); design flow (`flowRateOutletVelocity`) on all but one, which stays the pressure reference; the `outletT` function object, `run_simulation.py` and the energy check become **flow-weighted across all return patches**; log backflow per patch | [OF-prgh] |
| Settled: outlet T within 0.5 K over 400 iterations, heat balance 3 % | Too loose: guideline is energy 1 %, mass 0.1 %, key values steady to 4 digits | New criteria (below) | [ChenSrebric02, Celik08] |
| Coarse vs medium compared by eye | Insufficient | Three-grid GCI (below) | [Celik08, SørensenNielsen03] |

Realizable k-ε is added as an option for a sensitivity run. k-ω SST is not the default: it
under-predicted turbulence by about 50 % in the Blay mixed-convection case [Zhang07]. The
benchmarks in [10](10-validation.md) settle the default.

## Graded structured grid

Keep `blockMesh` and the structured (i, j, k) numbering that `select_cells.py`, `slice_layers.py`,
the probes and the viewer rely on. Change one spacing into three arrays of grid lines.

| File | Change |
| --- | --- |
| `case/mesh_grid.py` | `MeshGrid` holds `x`, `y`, `z` line arrays. `grid_for_room` places lines on every device, body, opening and wall edge, then fills between them with spacing graded from the local target (below) at a growth ratio ≤ 1.2. `centres()`, `indices()` and `cell_volume` become per-cell arrays |
| `case/write_case.py` | `_block_mesh` writes one block with `edgeGrading` from multi-section grading, or a block per interval if simpler; `_face_box` and the radial-diffuser face area use actual face areas |
| `case/select_cells.py` | Volumes from per-cell sizes; `_grown` grows to the local cell |
| `case/slice_layers.py`, `case/summarise_results.py`, `case/mesh_preview.py` | Slices as non-uniform 2D grids (edges arrays) |
| `index.html` | Heatmaps and the grid overlay draw cells of varying size |

Mesh presets become targets per region, not one size:

| Preset | Diffusers, fans, bodies | Occupied zone (0–2 m) | Elsewhere | Office cells (estimate) |
| --- | --- | --- | --- | --- |
| `coarse` | 10 cm | 20 cm | 30 cm | ~20 k |
| `medium` | 6 cm | 12 cm | 20 cm | ~80 k |
| `fine` | 4 cm | 8 cm | 15 cm | ~300 k |
| `facility` | 10 cm | 50 cm | 1.5–3 m | set by a cell budget ([07](07-facilities.md)) |

Diffusers get at least 4 to 6 cells across [SrebricChen02]; the ceiling jet needs 5 to 10 cm cells
next to the ceiling.

`snappyHexMesh` stays the fallback only where a structured grid can't follow the geometry (decision 1).

## Convergence

`case/steady_state.py` replaces `is_settled` with:

1. At least 1,500 iterations in total (today's minimum, kept) and 300 after the source ramp ends.
2. Mass: |Σ supply − Σ return| / Σ supply < 0.1 %.
3. Energy: |heat removed − heat added| / heat added < 1 % (was 3 %).
4. Monitors steady: outlet T and 6 to 12 occupied-zone **point monitors** (T and speed; new
   `probes` function object `monitors`) change by less than 0.05 K and 2 % over the last 200
   iterations.
5. If 4 fails because the monitors oscillate with no trend, turn on `fieldAverage` and average
   over at least 1,500 more iterations [Ramponi12, Blocken15]. Report the oscillation amplitude.
   Above about 0.3 K or 20 % of local speed, flag the run as unsteady and suggest a transient run
   (`buoyantBoussinesqPimpleFoam`, [05](05-people-and-openings.md)). (The thresholds are our
   judgement, not a published value.)

`summary.json` gains `convergence: {mass_pct, energy_pct, monitors_steady, averaged,
oscillation_k, oscillation_pct}` and `yplus: {p5, p50, p95}` (`yPlus` function object at the end).

**Changing settings during a run** (raising relaxation after the ramp, switching k/ε schemes after
500 iterations, starting `fieldAverage`): rewrite `system/fvSolution`, `fvSchemes` or
`controlDict` in place while the solver runs; `runTimeModifiable` is already on, which is how
`_request_stop` ends runs today. No restart.

## Grid convergence index

A new CLI, `python -m simulation.case.grid_study <room.yaml>`, runs coarse, medium and fine, then
follows Celik et al. [Celik08]:

1. Representative cell size h = (V / N)^(1/3) per grid (a graded grid isn't refined uniformly); r = h_coarse / h_fine > 1.3 for each pair. If the presets don't give that, the grid study scales all three region targets by one factor per level.
2. Observed order p by fixed-point iteration (non-constant r form).
3. GCI_fine = 1.25 · |φ₁ − φ₂| / |φ₁| / (r₂₁^p − 1), and the Richardson-extrapolated value.
   Temperatures enter as the **rise above supply** (T − T_supply), not in °C, so the relative
   error is meaningful.
4. Quantities fixed in advance: mean occupied T, mean occupied speed, head-to-ankle ΔT,
   share with |PMV| ≤ 0.5, draught share, and T and speed along two vertical lines.
5. Report the share of line points converging oscillatorily.

Prerequisite: each grid converged (above), and identical watts and openings on every grid.
`select_cells.py` scales each zone's source to its object's watts after snapping, so box
snapping can't change the load.

## Uncertainty bands

Boundary conditions, not turbulence models, dominate indoor CFD uncertainty [ChenGorle22, Singh25].
`python -m simulation.case.uncertainty <room.yaml>` samples uncertain inputs and runs 8–16 cases;
details and defaults in [10](10-validation.md) (C71).

## Tests

- `test_mesh_grid.py`: lines fall on device edges; growth ≤ 1.2; centres and indices round-trip
  on a graded grid; uniform grid still works.
- `test_write_case.py`: snapshot `fvSolution` (SIMPLEC, relaxation), `fvOptions`
  (`buoyancyTurbSource`), outlet BCs with two returns, `monitors` and `yPlus` function objects.
- `test_steady_state.py`: each criterion, the oscillation path and averaging trigger.
- `test_grid_study.py`: GCI against Celik et al.'s worked example (Table 1 of [Celik08]).
- OpenFOAM smoke test on a graded grid: sealed box exhaust within 1 % of analytic.

## Measured

To fill in: office cells and runtime per preset; GCI for the office.
