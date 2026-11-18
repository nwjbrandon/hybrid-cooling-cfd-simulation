# Progress

Plan written 2026-11-17. Building on branch `simulation-improvements` (one commit per PR). Start with **Start here** in the
[README](README.md#start-here-for-the-agent-building-this).

## Where we stopped (2026-11-18)

PRs 1 to 20 are committed (19 and 20 in one commit). The plan's 20 PRs are built; what's left is the open items below and To verify. After them, on branch `stacked-terminal`: terminals on several storeys (08, Storeys) and the multi-storey demo terminal; its whole case (2.9 M air cells, about 12 GB) waits for the cluster or a bigger machine. First drill-downs (facility mesh, one pass): the departure hall closes to −0.7 % but is 1.7 K cooler than the network (22.7 against 24.4 °C; its door to the central hall exchanges 13.6 m³/s against the formula's 5.3); the central hall, with five pressure openings at three heights, has 53 m³/s through-flow at the lounge door and a 12.6 % energy imbalance, unsteady: the drill-down through-flow item below, worse with openings at several heights. Still open from earlier PRs:

1. The gate-holdroom `boarding` run was stopped at iteration ~2,900 (run folder
   `20261117-060534-f6b61d`, unfinished): re-run it (`simulate gate-holdroom --scenario
   boarding`, about 50 min) and record the door's exchange in how-it-works.
2. Re-run the validation table (every library room on coarse, the office on medium) on the
   committed code and update how-it-works; the minimum-supply finder on the office in CFD.
3. The two PR 10 items under To verify: the data hall's heat balance, and a ceiling-diffuser
   model that passes the throw test.
4. PR 13: the departure hall on the facility instance (Terraform written, not applied); the
   atrium's unsteadiness and 12 % heat imbalance (To verify).
6. PR 15: run the demo terminal on a cluster once the region's `hpc7g` is confirmed (needs an
   AWS apply and spending: the user's call); check the laptop pace holds on Graviton and the
   host/container Open MPI pairing under `srun`.
5. PR 14: the O2 buffer and speed-limit changes touch every room with a door: the holdroom
   `boarding` re-run and the validation table re-run (items 1 and 2) cover them. The opening
   heat accounting with large through-flow (To verify).

## Plan changes

Record here any change to the plan made while building (what, why, which part was edited).

- 2026-11-17, before building: a cold-read review found about 40 handoff issues; all fixed in the
  plan. Main ones: one cooling-effect path (in-house, with `pmv_ppd_ashrae` as the test oracle);
  bladeless fan default B; fan `speeds` schema and thrust units (÷ ρ); one 300-iteration source ramp;
  openings defined in room files and only paired in terminal files; per-return patches; heat source
  `kind` unchanged (new `subtype`); `target_room_c` defined; ruamel.yaml only; GCI on temperature rise;
  old-request compatibility rule and fixture recipe; full change-to-PR table in 13; validation
  acceptance for every case; Start here rules 9–12.

- 2026-11-17, PR 1: fixture run folders are named `v1-meeting` and `v1-office`, and their
  `status.json` ids were changed to match, because `list_runs` finds a run by its status id.
- 2026-11-17, PR 1: `/api/rooms/check` takes the raw file text (YAML or JSON) rather than a parsed
  `Room`, so it can report line and column; **Download room** posts the room to the new
  `POST /api/rooms/yaml` (the viewed room may be an upload, not in the library).
- 2026-11-17, PR 1: the reference PDFs are kept out of git (`references/**/*.pdf` in
  `.gitignore`); `references/README.md` is committed.
- 2026-11-17: the page is checked with a headless Chromium script kept outside the repo (the plan
  has no browser harness); it opens each run at all six steps by link, plays **Solve**, and
  uploads and downloads a room.

- 2026-11-17, PR 1b: the flow-balance and "opening on an internal wall" warnings wait for return
  design flows (PR 3, C7) and openings (PR 8). "Object past the walls" applies to diffusers and
  grilles only: zones of people, lights and equipment may cover an L-shaped room's bounding box,
  since only their cells inside the room are used. The cell budget for the warning is 3 M cells.
- 2026-11-17, PR 1b: the room schema describes files as written (expressions, patterns, list
  operations, scenarios) and requires nothing at the top level; resolving validates fully.
- 2026-11-17, PR 1b: `/api/rooms` includes each file's source text, so runs of library rooms save
  `source.yaml` too.

- 2026-11-17, PR 1c: editing happens on the top view (2D canvas); the 3D view still updates with
  each edit but isn't a drag target. Items are placed in the room's middle and then dragged,
  rather than dragged from the palette. Undo/redo are snapshots of the YAML text for editor
  operations; typing in the YAML pane has CodeMirror's own undo.

- 2026-11-17, PR 2: pythermalcomfort 4.8.1's `cooling_effect` fails (returns 0 with a warning)
  for about 13 % of cells between 0.10 and 0.14 m/s relative speed. The demo fills those in
  linearly from 0 at 0.1 m/s to the first solved speed (0.15 m/s for direct cells) and counts
  them (C32); this differs from `pmv_ppd_ashrae` there by up to 0.08 PMV, deliberately.
- 2026-11-17, PR 2: run format version 2 (PMV null outside each model's range; `comfort`, ISO
  categories and out-of-range shares in the summary). Version 1 runs read unchanged and show
  their old cards. Old summary keys (`pct_pmv_adjusted_within_0_5`, `_within_1`,
  `pct_pmv_within_1`) are still written.
- 2026-11-17, PR 2: `Scenario.fans_controlled` (default true) sets ASHRAE's 2 m/s or 0.8 m/s
  limit; it is set in room files, not yet on the page form. The ISO dynamic-clothing sensitivity
  case (06, fix 8) is not built: ASHRAE needs no change below 1.2 met.

- 2026-11-17, PR 3: in v2512 `surfaceFieldValue` with `names` needs at least one literal name; a
  list of only regexes falls back to requiring `name`. Patches are listed by name.
- 2026-11-17, PR 3: the "monitors steady" test (0.05 K over 200 iterations) is almost never met in
  buoyant rooms, so most runs take the averaging path. The trend test that decides when to start
  averaging uses the outlet and the **mean** of the point monitors (single points in plumes wander
  slowly), comparing the two halves of the last 1,000 iterations (shift above a quarter of the
  swing and 0.1 K = still drifting). Averaging starts no earlier than iteration 2,000. Amplitude is
  half the peak-to-peak swing. Thresholds are our judgement, as the part said.
- 2026-11-17, PR 3: return design flows default to shares of the supply by grille face area
  (`Return.flow_m3_h` overrides); the largest share is the pressure reference. Backflow per return
  patch is not logged yet.
- 2026-11-17, PR 3: run format version 3 (per-return patches, monitors in `history.json`,
  `convergence` and `yplus` in the summary).

- 2026-11-17, PR 4: the graded grid is built by `blockMesh` with uniform cells of the same counts,
  then Python rewrites `constant/polyMesh/points` onto the graded lines (blockMesh numbers points
  `i + (nx+1)(j + (ny+1)k)`, checked on a 3 × 2 × 1 block). Multi-section `simpleGrading` was
  tried first and dropped: it can't put lines on arbitrary positions. `checkMesh`: aspect ratio
  1.75, zero non-orthogonality and skewness on the meeting room.
- 2026-11-17, PR 4: lines are placed by equidistributing 1/size of a growth-limited target
  (size <= t(y) + 0.2 |x - y|), landing exactly on the bounds and every footprint corner;
  device, obstacle and occupied-zone edges are not forced lines (cells are picked by centre, as
  before). Measured growth <= 1.22 per cell.
- 2026-11-17, PR 4: **preset targets changed from part 02.** On a structured grid a refined band
  spans the whole room, so part 02's targets give about 5 times its cell estimates (office coarse
  106 k, not 20 k; gate holdroom 1 M). Coarse is now 15/25/35 cm (4 cells across a 600 mm
  diffuser, part 02's minimum), medium takes part 02's coarse (10/20/30) and fine part 02's medium
  (6/12/20). Office: 43 k / 106 k / 406 k cells in the bounding box.
- 2026-11-17, PR 4: supply faces now have `alphat` fixed at 0: the fixed-temperature supply face
  was conducting heat out of the warm air next to it, invisible to the exhaust-based energy check
  (meeting room on the graded grid: -4.5 % -> -2.8 %). A residual heat-balance deficit of about
  1-5 % remains in unsteady rooms (open; revisit after the fan thrust model in PR 5).
- 2026-11-17, PR 4: the uncertainty CLI varies outdoor temperature ±1 K as a stand-in for wall and
  slab surface temperatures until walls carry heat (PR 6).

- 2026-11-17, PR 4b: **not built yet**: the opt-in "Full 3D recording" with a level-of-detail
  pyramid streamed by block (`volume_lod.py`, `?level=`/`?block=`, part of C111). Rooms above
  250,000 air cells are downsampled by stride instead; build the pyramid with the facility rooms
  (PR 13), where it's first needed.
- 2026-11-17, PR 4b: the isosurface uses three.js's `MarchingCubes` addon on a 56³ resampling,
  on the main thread rather than in a Web Worker (a fraction of a second for these rooms); move
  it to a worker if big rooms stutter. Volume probes are ASCII (13 MB of `postProcessing` text for
  the coarse meeting room run); binary probe output is part of PR 12's I/O work.

- 2026-11-17, PR 5: `Room.fan_model` defaults to `thrust`, not the first plan's fixed velocity:
  rule 9 keeps old files validating (they do), and the point of C17 is to change the behaviour.
  `fixed_velocity` stays available per room.
- 2026-11-17, PR 5: the office's fan thrust (0.074 N) is calibrated to the consultant's 1.08 m/s
  peak at 1.2 m with B = 5.8 (to verify): one figure, recorded in the room file as an
  assumption. On the coarse grid the 0.3 m bladeless units are under two cells across, so they
  use fallback A (a disc with the same thrust); body B applies from medium up.
- 2026-11-17, PR 5: the sealed-box smoke test now gives its diffuser the whole face as free area:
  with the default 15 %, the 2 m box's jet oscillates ±1.2 K and the averaged balance is +2.4 %.
  Typical free-area shares by kind (`EFFECTIVE_AREA_SHARE`) other than ceiling diffusers, and the
  slot throw constant (3.0), are typical values to replace with catalogue data.
- 2026-11-17, PR 5: the box method holds velocity in its box (`vectorFixedValueConstraint`), so
  like the old fans it doesn't conserve mass cell by cell; it is used only for slots and nozzles.

- 2026-11-17, PR 6: **walls are semi-implicit sources, not patches.** `externalWallHeatFluxTemperature`
  is in `libthermoTools` and needs a `kappa` field (`kappaMethod lookup`), which the Boussinesq
  solver doesn't have; the `codedMixed` fallback needs a compiler, and the run image has none.
  Each wall's opaque part and glazing band is a `scalarSemiImplicitSource` beside it, Q = U A
  (T_out - T_air): the same responsive heat. C13 (`alphatJayatillekeWallFunction`) therefore
  doesn't apply. Surface temperatures for MRT come from T_air + q / h_in (7.7 W/m²K).
- 2026-11-17, PR 6: per-point MRT uses exact solid angles (a sphere) instead of ISO 7726's
  person angle factors, whose constants were recalled, not checked (rule 6). Radiant asymmetry
  uses projected solid angles. SolarCal's direct-beam term only, with A_p/A_D 0.25 and
  absorptivity 0.67 marked to verify. Obstacles aren't radiant surfaces.
- 2026-11-17, PR 6: the case files the solver re-reads are now written atomically: an office
  run failed when the solver read `controlDict` half-written during the stop request.
- 2026-11-17, PR 6: the smoke test checks part 10's V1 (exhaust within 1 % of analytic) and
  allows 3 % energy error for averaged runs; the sealed box's plume oscillates ±2.4 K and its
  averaged balance scatters between -0.5 and -2.8 % from run to run.
- 2026-11-17: the validation table was not re-run after PR 5 (the graded grids make the set about
  2.5 h); it is re-run once, after PR 7 (not PR 6: PR 7's fixes change every room's numbers).

- 2026-11-17, PR 7: **a wall grille flush with the ceiling or floor also took the first row of
  ceiling (or floor) faces.** The patch box was grown by half a cell across the wall, which
  reached the centres of the perpendicular faces beside it, so part of the supply blew at right
  angles to the grille. V2 found it (the slot jet dropped to 0.2 u0 a metre from the inlet); the
  box now grows a quarter cell across the wall. Every room with wall grilles at the ceiling or
  floor changes.
- 2026-11-17, PR 7: thrust-fan zones are at least 1.5 cells in radius and 2 cells deep: the
  L-shaped lounge diverged at iteration 59 with 1.3 N on one to four coarse cells. The lounge's
  two small fans had no thrust given (so 1.3 N from flow and disc); they are now the office's
  calibrated bladeless units (0.074 N), recorded in the room file as an assumption. The holdroom's
  HVLS fans and the Level 7 ceiling fans keep the flow-and-disc thrust, marked uncalibrated.
- 2026-11-17, PR 7: the T solver is capped at 50 iterations per outer iteration (`maxIter 50`):
  in the isothermal V2 case it otherwise ran to 1,000 every iteration.
- 2026-11-17, PR 7: the image sets `OMPI_MCA_mpi_yield_when_idle=1`: with more ranks than free
  cores, Open MPI's busy-waiting ranks stalled runs.
- 2026-11-17, PR 7: V2's acceptance (part 10: no worse than published RANS) isn't tabulated in
  our sources, so 0.1 u0 RMS on every line is a working bar until checked against [Zhang07]'s
  figures. V3–V5, V7 and V12 publish their data in figures only: they need digitising by hand
  (To get by hand), so PR 7 ships V2 only and the turbulence decision (C58) rests on V2 alone.
- 2026-11-17, PR 8: the O2 buffer is 1.5 door heights deep (2 to 6 m) and the door's width plus
  up to 2 m each side, not "several door heights": a 6 m buffer was bigger than a small room.
  The door-formula test passes at that depth (15 % over the formula). The buffer's top and far
  sides are the boundary; the ground is a wall; the wall beside the door is a baffle
  (`createBaffles`). The exchange is measured on the door plane (a faceZone), because air also
  circulates through the buffer's far sides without passing the door.
- 2026-11-17, PR 8: opening `p_rgh` is `totalPressure` (p0 0), not `prghTotalPressure`: in the
  Boussinesq solver outside air at rest has uniform `p_rgh`, and `prghTotalPressure` looks up a
  `rho` field the solver doesn't have.
- 2026-11-17, PR 8: with an opening open, every return takes its design flow (no pressure
  reference among the returns); a room designed to run positive or negative needs a return share
  setting, not built.
- 2026-11-17, PR 8: air curtains are a held-velocity strip under the door head, not a slot jet with
  a paired intake. In the door test room a 6 m/s curtain tripled the exchange (E = -2.0) and a
  1.5 m/s one cut the heat by a third with a 13 % energy error: indicative only.
- 2026-11-17, PR 8: scenarios open and close doors by name (`door_states`); the gate holdroom
  gained its aerobridge door (closed) and a `boarding` scenario. The aerobridge is taken as
  outdoor air. `Scenario.outdoor_rh_pct` (60 %, to set per site) gives the moisture of air coming
  in through openings.
- 2026-11-17, PR 8: V8 (doorway exchange) can't use Steckler 1982: its tests are fires (62.9 kW,
  a hot layer some hundreds of K above ambient), outside the Boussinesq solver's range. The door
  formula OpenFOAM test stands in until a low-ΔT doorway dataset is digitised (Kalliomäki's
  thesis has one in figures). V9 (person plume) waits for Sankaran 2024 and Licina 2014 (To get
  by hand).
- 2026-11-17, PR 8: **runs are now reproducible.** The relaxation change (300) and the switch
  to second-order k and ε (500) were written when the 2 s poll noticed the iteration, so two runs
  of the same request differed (the sealed box: 23.03 °C under pytest against 23.24 °C from the
  CLI, from iteration 500 on). The solver now stops at 300 and 500 and restarts; readers follow
  the per-restart `postProcessing/<name>/<start>/` folders. Two sealed-box runs then gave
  identical outlet histories. The averaging start is still picked by the poll, which only moves
  the averaging window. The exhaust's CO₂ is averaged over the same window as its temperature
  (it was the last value, and the CO₂ test missed its 5 % bar on that).
- 2026-11-17, PR 8: the `simulate` CLI takes `--scenario NAME` and uses the room file's own
  `scenario:` section as the default.
- 2026-11-17, PR 8: run format 7 (CO₂, age and RH slices; `air_quality` and `openings` in the
  summary; volume files include the buffer air).
- 2026-11-17, PR 9: the report is server-side HTML (`GET /api/runs/<id>/report`, maps drawn
  with matplotlib from the run's slices), not a print view of the page: it needs only the run
  folder, renders runs of every format, and is tested without a browser. Print to PDF from
  the browser.
- 2026-11-17, PR 9: the minimum-supply finder's "keeps every check green" became: occupied mean
  at most 26 °C, mean ASHRAE PMV at most +0.5, and no diffuser or fan red. The zone check's
  ±0.5 PMV band is red for an over-cooled room (the office at design supply is mostly below
  -0.5), so "all green" isn't monotonic in the supply and can't be bisected.
- 2026-11-17, PR 9: dumping, and "near a device" (within 1.5 m in plan, or the device's half-size
  plus 1 m, or a fan's diameter), are our rules; no source gives them.
- 2026-11-17, PR 9: the fan-first comparison reports sensible cooling (heat the supply removes)
  and fan power, not chiller energy: a chiller model (COP against supply temperature) isn't in
  the tool.
- 2026-11-17, PR 9: the sweep page is a table per sweep (inputs, occupied mean, PMV, SET, pass,
  link to each run), not a plot.
- 2026-11-17, PR 12: measured first. Solving is over 95 % of every run (meshing at most 20 s,
  scoring at most 30 s on the 509 k-cell office floor), so the mesh cache, binary field I/O,
  chunked cell selection and faster post-processing weren't built: they would save under 5 %.
  Chunked selection comes back with facility-size rooms (PR 13).
- 2026-11-17, PR 12: one rank per 10,000 cells (was 2,000), from the office at 1, 2, 4 and 8
  ranks (0.160, 0.090, 0.051, 0.069 s an iteration). The queue now shares the cores: runs
  start in order while their ranks fit, so small runs go side by side.
- 2026-11-17, PR 12: warm starts copy the source run's final internal fields and start at
  iteration 1,700, past the ramps and scheme switch, instead of `mapFields -consistent` (the
  meshes are identical cell for cell, checked by a mesh signature, so a copy is exact and
  needs no tool). Gain on the office `peak` scenario 1.3x (3,105 against 4,080 iterations),
  result within 0.06 K. Warm starts are explicit (`--warm-start`) and chained by sweeps; the
  page doesn't pick a source by itself, so runs stay reproducible from their request.
- 2026-11-17, PR 12: memory: psutil samples the run's process tree every 0.5 s; per-stage
  peaks go in `status.json` (stages) and `summary.json` (`resources`). The guard uses 360 MB +
  110 MB a rank + 4 kB a cell (data hall: about 3.8 kB measured) against 80 % of the
  container's memory.
- 2026-11-17, PR 12: a single-precision build, Graviton flags, GAMG tuning, a GPU solver and
  the impulse-based preview solver are not done: each needs a custom OpenFOAM build or cloud
  hardware (no AWS spend in this build). Left as evaluations.
- 2026-11-17, PR 11: the "sample DXF plan" is our own, drawn with ezdxf by a script, not
  downloaded: a public plan would need checking for licence and layer names, and the import's
  layer names can be changed with `--layer`. Door and obstacle heights aren't in a 2D plan, so
  they are options (2.1 and 1.1 m); a plan's loads are left for the user to add.
- 2026-11-17, PR 10: levels are slabs (walkable polygon obstacles with the voids as holes),
  and a raked floor is a `walkable` obstacle, so one rule gives the occupied zone everywhere:
  0.1 to 1.8 m above the highest floor under each cell. Polygon obstacles take `polygon` and
  `z_m`; `centre` and `size` come from them. The editor moves a polygon obstacle by shifting
  its outline; drawing polygons waits for the plan import (PR 11).
- 2026-11-17, PR 10: `systems:` give each unit a supply temperature (`supply_c`) and ducts;
  a room's `ducts:` stays as the one-unit shorthand. There is no per-system scenario knob: a
  named scenario changes a unit through the room (`systems: {set: ...}`), and `levels` and
  `systems` take list operations like the other lists.
- 2026-11-17, PR 10: **the library throw test fails.** Titus TMS 600 at 257 L/s: simulated
  throw +82/+97/+37 % (0.8/0.5/0.3 m/s) on coarse and +180/+176/+64 % on medium; with A_k
  0.2 m² it is -51/+21/+21 %. The 4-way momentum model's four axial jets decay more slowly
  than a square-cone diffuser's near-radial spread, so no free area fits. Not tuned away:
  recorded in how-it-works; a radial ceiling-diffuser model (or one fitted to the catalogue
  throw) is open (To verify). The test is a command (`simulation.throw_test`) with results in
  `validation/results/`, not a pass/fail pytest, until the model can pass it.
- 2026-11-17, PR 10: the solver now starts from U = (1e-6, 1e-6, 0) m/s, not 0. OpenFOAM's
  `buoyancyTurbSource` divides by the horizontal speed in the ε source, which was exactly 0 on
  the axes of Level 7's ceiling fans (the mesh is symmetric about them): a floating-point
  exception on iteration 1. With the tiny start it runs.
- 2026-11-17, PR 10: dumping is only checked for supplies above the occupied zone: the data
  hall's floor tiles were flagged for putting cold air low, which is their job.
- 2026-11-17, PR 10: the office floor's 120 duct segments are written by
  `scripts/office_floor_room.py`, not by hand.
- 2026-11-18, PR 19 and 20 share one commit: their changes interleave in the same files
  (room kinds, checks, the summary's seats, the vehicle template script).
- 2026-11-18, PR 20: **equivalent temperature without ISO 14505-2's constants**: each segment
  is a virtual sensor at Rolle's 200 W/m², and its calibration is the model's own still-air
  coefficient, so still uniform air is its own equivalent temperature. Votes and zones are
  Rolle's published regressions [Rolle22], not Nilsson's diagrams (figures only). The
  radiative coefficient 4.7 W/m²K and the McAdams outside coefficient are to verify.
- 2026-11-18, PR 20: the sun through glazing panels is traced on the grid and given to the air
  beside what it lights (decision 15, option a), not as `externalWallHeatFluxTemperature` on
  patches; sun on an occupant heats their cells, not their segments' radiant temperature.
  Glazing panels carry sun only; the car's glass conducts through its `external_walls`.
- 2026-11-18, PR 20: **the vehicle pull-down isn't built**: a car's lumped model needs its
  masses, areas and glazing, which no saved paper gives (the aircraft one has them); Vanos18's
  soak values have no matching inputs to test against. Cars are scored steady, with the climate
  control solving the supply temperature (`target_room_c`).
- 2026-11-18, PR 20: rooms may be from 1.0 m tall (a car cabin is 1.2 m).
- 2026-11-18, PR 19: buses and train cars reuse the cabin cross-section (`kind: bus`,
  `train_car`) with near-vertical sides, so doors are ordinary openings; the car's height is
  its crown, so ceiling vents sit on a face the grid has. Routes are a lumped model of the
  car's air (`simulation/route.py`), with a door-cycle CFD run of one stop for detail, not a
  transient CFD run over the whole route. Platform screen doors are a platform temperature,
  not geometry. Underground runs (no sun) aren't modelled: the sun stays on.
- 2026-11-18, PR 19: door cycles take several doors opening together (`--door` repeated).
  Seat ankles fall back to the lowest air beside the legs where the floor layer under a seat
  pan is a solid crevice.
- 2026-11-18, PR 19: B2-B6 aren't built: the papers give few results as numbers in text
  (recorded in how-it-works); the Michigan bus's geometry and air system shape the bus template.
- 2026-11-18, PR 18: the pull-down model takes two inputs Zaparoli and de Andrade don't print:
  the crown's solar absorptivity (1.0) and the flow (their stated minimum, 0.012 kg/s a
  passenger). With them it reproduces the paper's statements (below 25 °C after 2,000 s;
  floor still cooling at 4,000 s); the paper gives no curve values to compare more closely.
- 2026-11-18, PR 18: gate snapshots pass the pull-down's surface heat to the cabin CFD as
  heat sources on the lining and floor (split equally), not as wall temperatures: the room
  model has no wall temperature. The perfect-gas transient (`buoyantPimpleFoam`) option isn't
  built. The PCA unit is a terminal system and room supply, not a library item: no vendor
  figures were used.
- 2026-11-18, PR 18: gate 1 of the demo terminal is now boarding (its own variant, aerobridge
  door open) with a jet bridge and an aircraft as spaces; the other gates keep the door shut.
- 2026-11-18, PR 17: **correction to the PR 10 entry**: OpenFOAM's `buoyancyTurbSource` (ε)
  computes tanh(|u/v|), horizontal speed over the vertical component, and guards only u (its
  source, master branch). A cabin section crashed on iteration 1 because 11 cells one layer
  high in the staircased lining had a vertical velocity of exactly zero. Such cells are now
  solid in cabins, and stray pockets of air are dropped in every room. (Giving the still-air
  start a vertical component too was tried and dropped: it shifted the smoke test's oscillating
  plume enough to fail its 0.1 % mass check, and the cabin doesn't need it.)
- 2026-11-18, PR 17: a cabin is a `kind: cabin` room whose `section` (y-z) cuts the cells, on
  today's grid along x, rather than a new axis in the mesher (part 14); `periodic` makes the
  x ends a cyclic pair. Air properties follow `cabin_pressure_kpa` (taken at 22 °C) in the
  case, the estimate and the energy checks; ducts, fans and the terminal network stay at sea
  level.
- 2026-11-18, PR 17: **A1-A4 aren't built.** The MD-82, Purdue, DLR and Tianjin papers print
  their measured profiles only in figures, without the points' coordinates, and the MD-82's
  cross-section only as a laser scan (no coordinates). Numbers they do state in text are
  recorded in how-it-works for when the figures are digitised.
- 2026-11-18, PR 17: supply is given as m³/h on the slots, not kg/min per passenger; the air
  properties show what a volume flow carries at altitude. Gaspers keep their own flow on top
  of the scenario's supply. In-flight PMV is labelled "sea-level PMV".
- 2026-11-18, PR 16: **O3 doors switch the mesh, not a porous zone.** Part 05 says a cellZone
  switched blocked/open by porosity. Tried in turn: a momentum sink following a time table
  (drove the door cells to the 30 m/s limit with either sign), a velocity constraint and a
  Darcy zone of 1e9 1/m² with `timeStart`/`duration` (both left the door passing what an open
  door does). The run now alternates two meshes with the same cells, door open and door faces
  as a baffle wall, carrying the cell values across at each switch. The exchange is measured
  row by row up the door plane: summing |flux| face by face counted face-to-face noise as flow.
- 2026-11-18, PR 16: calibration's optimiser uses CFD by finite differences (one run per input
  per step), not the surrogate the plan names: no room has enough runs for a surrogate yet, and
  the code takes any simulator, so a surrogate can stand in later. Checked on synthetic sensors
  and on a CFD run standing in for the room, as no measured data exists.
- 2026-11-18, PR 16: the surrogate is POD with RBF interpolation (the plan's first step),
  checked on a nine-run sweep of the meeting room; the neural operator and BEAR-CFD benchmark
  wait for a few hundred runs. Its preview shows in the instant estimate, not as slices.
- 2026-11-18, PR 15: **level C joins the spaces into one structured grid**, not graded grids
  per space joined at openings (part 08): the union footprint, solid over lower spaces, shared
  walls as baffles (`partitions`) with gaps at paired openings, spaces as `regions`. The whole
  existing pipeline then runs it. The cost: the serial mesher builds the bounding grid, so the
  demo's coarse mesh (196 M cells, 274 GB) can't mesh on one node; per-space meshing is left
  for when a terminal needs it. snappyHexMesh (the plan's fallback) isn't used.
- 2026-11-18, PR 15: the cluster runs Python on the host and OpenFOAM through Apptainer from
  the release image, the solver under `srun` (`SIMULATION_TOOL_PREFIX`,
  `SIMULATION_MPI_LAUNCHER`), rather than the container's own `mpirun` across nodes. Cost uses
  the on-demand price looked up from the AWS price list at run time; no price is written in
  the code. Restart files are written every N iterations (from the measured pace, in hundreds)
  rather than by clock time, so the stage switches at 300 and 500 are still written.
- 2026-11-18, PR 15: results per space are summary regions shown on the existing run page; no
  tiles per space and level yet (the facility-mesh slices of an 11.5 M-cell case are the next
  thing to measure when one runs).
- 2026-11-18, PR 14: **the two-zone split** is not a fixed share of the height: the occupied
  zone runs up to the highest supply or 2 m over the highest floor (at least 3 m), and a roof
  zone under 1 m deep is merged. At mid-height the reclaim's ceiling diffusers fell in the roof
  zone and made it 6 K colder than the occupied zone. Supplies feed the occupied zone; the
  radiant part of roof-zone gains and the sun land on the floor (part 08 says only "occupied and
  roof").
- 2026-11-18, PR 14: **mixing between the zones** (`mixing`, a share of the supply) is an input
  that a drill-down fits from its CFD roof rise; its default is fitted to the arrival hall's
  drill-down. Without it a hall whose supply and returns are both low (the departure hall) has
  no way for roof heat to leave.
- 2026-11-18, PR 14: the network solves heat and mass together with SciPy's `root` (hybr, then
  Levenberg-Marquardt if that fails), and opening flow is integrated over 24 strips of height
  rather than switching between a large-opening and a small-opening formula: the strips give
  both formulas exactly. A group of spaces with no path outdoors has its first space's pressure
  held at 0 (it has no pressure level of its own).
- 2026-11-18, PR 14: drill-down coupling exchanges the air beyond each opening (temperature, CO2,
  pressure above still outdoor air at the room's floor) as new `Opening` fields; the CFD's
  occupied/exhaust share, CO2 share, air beside each opening and roof rise come back. The
  network's spare capacity is capacity at 26 °C return less the current load.
- 2026-11-18, PR 14: the terminal view is its own page (`/terminal`, `terminal.html`), not a tab
  of the 2,200-line `index.html`; a drill-down from it is an ordinary queued run tagged with its
  terminal and space. Terminal files and their rooms live in `rooms/terminals/` so the library
  list doesn't show them; the demo's variants `extends` the library rooms.
- 2026-11-18, PR 14: **O2 door buffers changed**: 1.5 door heights tall (at least 2 m over the
  door, at most the room) with a wall on top. A full-height buffer with an open top diverged
  beside the 8 m arrival hall's 3 m doors: cells at its top corners, open on three faces, drew
  air in at 190 m/s by iteration 7. Bisected by run: no openings stable, the 20 m open side
  stable, the internal 8 m door stable, the two outdoor doors divergent with or without the
  external wall.
- 2026-11-18, PR 14: the departure-hall drill-down test (part 08) is done on the arrival hall:
  the hall needs the facility instance. Occupied air within 0.9 K before coupling and 0.6 K
  after (two passes, flows settled to 4.8 %); the opening flows don't match (momentum the
  network lacks), recorded in how-it-works.
- 2026-11-18, PR 14: **every case carries a 30 m/s speed limit** (`limitVelocity`): a drill-down
  pass blew up at the edges of the 20 m open side by iteration 13 where the same case had
  survived on the pass before. It acts only in the first few dozen iterations; a run still
  capped at the end is red. Part 02 doesn't mention it; recorded here.
- 2026-11-18, PR 14: the default mixing between a tall space's zones is 50 times its supply,
  from the arrival hall's two drill-down passes (61 and 46): the CFD found that 8 m hall nearly
  mixed. Halls built to stratify need their own drill-down.
- 2026-11-18, PR 13: the `facility` preset gives devices 25 cm cells, not 10: on a structured
  grid each nozzle position refines a band across the whole hall, and 10 cm put the departure
  hall far over budget. Budget 3 M cells; a run over it is refused with memory and hours.
- 2026-11-18, PR 13: no viewer tiling: at 50 cm the halls' slices are small enough to load
  whole (chunked selection was not needed either).
- 2026-11-18, PR 13: **V10 (Chengdu terminal [Liu09]) is not built**: the paper lacks the hall
  width, supply flow and temperature and the loads, and its measured table is an image. An
  invented benchmark would test nothing; it waits for a terminal dataset (how-it-works).
- 2026-11-18, PR 13: room height cap raised from 20 m to 40 m (the atrium is 25 m).
- 2026-11-18, PR 13: the departure hall (1.67 M cells, about 8 GB on 8 ranks) is refused on
  the laptop; `deploy/` gains an optional facility instance (`facility_instance_type`, off by
  default, kept stopped) and `deploy/run-facility.sh`. Validated with `terraform validate`,
  not applied.
- 2026-11-18, PR 13: the room's grid is cached (by its JSON and preset): listing rooms with a
  cell count per preset took 4.8 s with the halls, 2.3 s cached.
- 2026-11-17, PR 7: the smoke test holds an averaged run's exhaust to 3 % of the rise, the same
  check as its 3 % heat balance (the 1 % of the exhaust's °C value was stricter than the energy
  limit it duplicates, and failed when averaging started late in the plume's swing).

## Research (2026-11-17)

- [x] Sources the user gave, saved in `references/` (Medium saved by hand by the user)
- [x] Solver numerics review (10 PDFs in `references/papers/numerics/`)
- [x] Supply devices and fans review (10 PDFs in `references/papers/devices/`)
- [x] Comfort maths review, checked against pythermalcomfort 4.8.1 source (5 PDFs in `references/papers/comfort/`)
- [x] People and openings review (9 PDFs in `references/papers/people-openings/`)
- [x] Industry tools review (5 PDFs in `references/papers/industry/`)
- [x] Recent papers 2022–2026, including arXiv (12 PDFs in `references/papers/recent/`; README finding 8, changes C68–C78)
- [x] Aircraft cabin CFD (10 PDFs in `references/papers/aircraft/`; part 14, changes C86–C97)
- [x] Cars, buses and trains (10 PDFs in `references/papers/vehicles/`; part 15, changes C98–C110)

## To get by hand

Retried on 2026-11-17 through every open copy OpenAlex lists (publisher, repositories, DSpace
APIs). Got the Kalliomäki thesis from Aalto's repository. The rest are behind bot checks (MDPI and
the Schneider site return "Access Denied", BCA returns 403, eScholarship and ScienceDirect serve a
challenge) or have no PDF in the open repository (EPFL holds only a licence file for Licina;
Fraunhofer's handle doesn't resolve). Open these in a normal browser and save into the folder shown:

- [x] Kalliomäki 2021, Aalto doctoral thesis → `papers/people-openings/kalliomaki-2021-exchange-airflows-doorways-thesis.pdf`
- [ ] Hu et al. 2024, Buildings 14:1355, https://www.mdpi.com/2075-5309/14/5/1355/pdf → `papers/people-openings/hu-2024-xianyang-airport-radiant-floor.pdf`
- [ ] Sankaran et al. 2024, https://athene-forschung.rz.unibw-muenchen.de/doc/147899/147899.pdf or https://publica.fraunhofer.de/handle/publica/464495 → `papers/people-openings/sankaran-2024-manikin-vs-human-plume.pdf`
- [ ] Licina et al. 2014, https://orbit.dtu.dk/en/publications/c2bbab07-8a8c-40de-a43c-70e9703896aa → `papers/people-openings/licina-2014-human-convective-boundary-layer.pdf`
- [ ] Tartarini & Schiavon 2020, pythermalcomfort, https://doi.org/10.1016/j.softx.2020.100578 → `papers/comfort/tartarini-2020-pythermalcomfort.pdf`
- [ ] Tartarini et al. 2020, CBE Thermal Comfort Tool, https://doi.org/10.1016/j.softx.2020.100563 → `papers/comfort/tartarini-2020-cbe-comfort-tool.pdf`
- [ ] BCA Green Mark 2021 CFD guideline, https://www1.bca.gov.sg/docs/default-source/docs-corp-buildsg/sustainability/20210909_cfd-guideline_r1.pdf → `papers/industry/bca-2021-green-mark-cfd-guideline.pdf`
- [ ] Schneider EcoStruxure IT Design CFD brochure, from https://www.se.com/us/en/product-range/61858-ecostruxure-it-design-cfd/ → `papers/industry/schneider-2026-it-design-cfd-brochure.pdf`

From the recent-papers review (all open access, but behind bot checks), into `papers/recent/`:

- [ ] Kent et al. 2023, doi:10.1016/j.buildenv.2023.110674 (the Singapore fan-first reference case)
- [ ] Tartarini et al. 2026, fan-first review, doi:10.1016/j.buildenv.2026.115218
- [ ] Buckle et al. 2026 fan-array dataset, doi:10.6084/m9.figshare.32354610 (validation V11)
- [ ] Soultanzadeh et al. 2025, airport DCV + CFD, doi:10.1016/j.buildenv.2025.114073
- [ ] Yan et al. 2024, airport terminal, doi:10.1016/j.enbenv.2024.10.001
- [ ] Chahardoli et al. 2025, swing door PIV, doi:10.3390/buildings16010054
- [ ] Lee, Faulkner, Zuo 2026, impulse-based fluid dynamics, doi:10.26868/30680611.2026.1294
- [ ] Sudirman et al. 2024, RANS/SAS/LES, doi:10.1016/j.buildenv.2024.112354
- [ ] Zhao et al. 2022, departure hall IEQ (PMC8894729)
- [ ] BEAR-CFD dataset, https://huggingface.co/datasets/alwaysbyx/Bear-CFD-dataset (large; only when building the surrogate)

From the aircraft review, into `papers/aircraft/`:

- [ ] DLR hot-day-on-ground vs cruise, CEAS Aeronaut. J. 2024, doi:10.1007/s13272-024-00739-5
- [ ] Talaat et al. 2021, Phys. Fluids, doi:10.1063/5.0044720
- [ ] KSU 767 mockup papers on CDC Stacks (cdc_190789, cdc_213528)
- [ ] Bosbach et al. ICAS 2006 and 2012, Raposo ICAS 2022, DLRK 2023 (fetched by the review but not kept)

From the vehicles review, into `papers/vehicles/`:

- [ ] Khatoon & Kim 2017, Energies 10:1710 (MDPI)
- [ ] Woodward et al. 2021, Atmosphere 12:1267
- [ ] Woodward et al. 2022, Indoor Air (PMC9827851)
- [ ] Danca et al. 2024, Phys. Fluids review (TU Delft repository)
- [ ] Scungio 2022, J. Phys. Conf. Ser.
- [ ] NREL SAE 2001-01-3077
- [ ] Singapore minibus air curtain, doi:10.1007/s12239-020-0015-x

To verify for vehicles:

- [ ] Windscreen solar transmittance values; outside h against speed (McAdams form)
- [ ] ISO 14505-2 calibration constants for equivalent temperature; Nilsson comfort zones
- [ ] EN 14750:2024 and EN 13129 comfort zones (buy); any LTA bus cabin temperature specification
- [ ] Standing passenger heat; EN 15663 densities from the standard itself
- [ ] Vehicle template dimensions

To verify for aircraft:

- [ ] Cabin widths and seat pitch from Airbus "Aircraft Characteristics" and Boeing "Airport Planning" documents
- [ ] ASHRAE 161-2023 limits against the standard itself (taken from NASEM 2026)
- [ ] Low-pressure PMV correction (Cui et al., Pang et al. 2014) before labelling in-flight PMV as corrected

Validation data in figures only (PR 7), to digitise into `validation/<case>/measurements.csv`:

- [ ] V3 Blay et al. 1992 mixed convection (profiles in [Zhang07])
- [ ] V4 Wang & Chen 2009 and V5 Chen 1998 / Chen 2020 profiles
- [ ] V7 and V12 (ChenGorle22) profiles
- [ ] Published RANS errors on V2 from [Zhang07] figures, to replace V2's working 0.1 u0 bar

## To verify

- [ ] Buy SS 553:2026 and SS 554:2026; encode temperature, RH, air speed limits (decision 14)
- [ ] ISO 7726 Table C.1 angle-factor constants (recalled in the review); MRT uses sphere solid angles until checked
- [ ] SolarCal projected area factor (0.25) and absorptivity (0.67) against ASHRAE 55 App. C
- [ ] ASHRAE Fundamentals ch. 18 heat gains per person and radiant fractions
- [ ] Data hall (coarse): unsteady (hot-aisle plumes swing 4.3 K), averaged heat balance +9.2 % (+5.7 % on a
  second run, PR 12),
  the instantaneous error 0 to +21 % and never negative (more heat leaves than goes in). Try
  the medium mesh and check the free return's backflow before trusting data hall results
- [ ] A ceiling-diffuser model that passes the throw test (PR 10)
- [ ] O3 door cycles: CFD lets in about the steady open-door rate times the open time (1.2 to
  1.4 m³ per 8 s), 2.1 to 2.4 times the per-cycle formula for a sliding door (0.57 m³, with our
  40 % sliding reduction); which is nearer a real door needs measurements (PR 16)
- [ ] Calibration against a real room's loggers (no data yet; the code is ready, PR 16)
- [ ] Bus doors at a stop (PR 19): CFD exchange 1.4-1.5 times the buoyancy formula with a
  0.3 m³/s through-flow the formula leaves out; the plan's 20 % isn't met
- [ ] The linear radiative coefficient (4.7 W/m²K) of the equivalent-temperature sensor and
  the McAdams outside coefficient 5.7 + 3.8 V, against their sources (PR 20)
- [ ] Car glazing transmittances (0.5 windscreen, 0.6 side and rear) are typical, not a
  product's (PR 20)
- [ ] Drill-down with large through-flow: the arrival hall's second pass closed its energy
  balance to -23 % (first pass +8 %) with 13 m³/s passing through; check how opening heat is
  counted when an opening's net flow isn't zero (PR 14)
- [ ] Mall atrium (facility): monitors swing 0.16 K (15 %), averaged heat balance +12.3 %; the
  check-in zone hit 6,000 iterations unsettled (+1.1 %, not trending) (PR 13)
- [ ] `externalWallHeatFluxTemperature` with `kappaMethod lookup` in `buoyantBoussinesqSimpleFoam` (spike)
- [x] `buoyancyTurbSource` works with `RNGkEpsilon` in v2512: `selectionMode all; rho rhok;` in
  `buoyantBoussinesqSimpleFoam` ("Applying buoyancyTurbSource to: epsilon and k"), checked 2026-11-17
- [x] `relaxationFactors` as Function1 of iteration in v2512: not used; `fvSolution` is rewritten
  after the ramp instead (`runTimeModifiable`), as the part allowed
- [ ] `hpc7g` availability in ap-southeast-1 (now also the cluster's default region, PR 15)
- [ ] Per-core pace on Graviton (`hpc7g`): the cluster plan assumes the laptop's 5 µs per cell
  and iteration; and Open MPI in the solver image against the host's under `srun --mpi=pmix`
- [ ] Measured centreline speed of the actual bladeless fan (hot-wire traverse); the office uses 0.074 N calibrated to the report's 1.08 m/s
- [ ] Round-jet decay constant B = 5.8 [Hussein94] against the paper (Pope 2000, Table 5.1 also quotes it)
- [ ] Measured data from a real room for calibration (none yet)

## Decisions (README)

All 14 decided on 2026-11-17: follow the recommendations.

- [x] 1. Graded `blockMesh`
- [x] 2. Bladeless fan as body with intake/jet pair plus thrust
- [x] 3. Turbulence model from benchmarks (RNG with buoyancy production until then)
- [x] 4. Wall patches to outdoors
- [x] 5. CO₂, age, moisture scalars
- [x] 6. Report as print view
- [x] 7. Bigger instance per run
- [x] 8. DXF, then editor, IFC later
- [x] 9. All three terminal levels
- [x] 10. AWS ParallelCluster
- [x] 11. YAML rooms
- [x] 12. Publish method and validation
- [x] 13. Heat split, no radiation solve
- [x] 14. Buy and encode Singapore standards
- [x] 15. Ray-cast solar for vehicles; radiation solver later

## Build (by PR, see 13)

- [x] PR 1: YAML rooms; format versions; replay fixtures (C1, C59)
  - Fixtures saved from `0d0e855` before any change (coarse meeting room 1,991 it., office 2,957 it.)
  - Checked: 119 unit tests, lint, OpenFOAM smoke test, a real meeting-room run from the YAML
    library (format.json + room.yaml written; occupied mean 22.0 °C vs 22.1 °C baseline, a
    difference from where the loose convergence check stops), page replay of both fixtures and
    the new run through all six steps with **Solve** playback, YAML upload/download, positioned
    upload errors
- [x] PR 1b: templates, patterns, vars, named scenarios; CLI; live 3D preview (C79, C80, C82, C83 named scenarios, C84)
  - Templates: open office, meeting room, classroom; `office-level-7-east` extends the open office;
    `office-level-6` carries the first plan's scenarios (reduced-supply, no-fans, peak)
  - Checked: 192 unit tests, lint, smoke test; page: scenario picker, editor (CodeMirror loaded,
    live 3D and facts update, errors underlined and listed with line), **Run all scenarios** queued
    and ran 4 office runs (default 22.4 °C, reduced-supply 25.9 °C / PMV −0.15, peak 23.5 °C,
    no-fans max speed 0.8 m/s vs 2.9 m/s), a scenario run replays all six steps
  - reduced-supply hit the 5,000-iteration cap without settling: to be fixed by PR 3 (C4)
- [x] PR 1c: 3D room editor with YAML round trip (C85)
  - `simulation/room_edit.py` applies editor operations with ruamel round trip; library files
    round-trip byte for byte; `/api/rooms/edit`
  - Checked: 214 unit tests, lint, smoke test; page (headless Chromium): add from palette, drag
    with snap, arrow nudge, property edit, invalid edit refused with the YAML unchanged, repeat as
    a line pattern, L-shaped footprint drawn with right-angle snap, undo/redo, comments kept,
    duplicate id refused on save, saved under a new id, then a coarse CFD run of the edited room
    succeeded (3 fans, L footprint: occupied 23.2 °C, max 2.3 m/s)
- [x] PR 2: comfort fixes; CE lookup table (C29, C30, C31, C32, C33, C34, C35, C36, C66)
  - Checked: 223 unit tests (adjusted PMV equals `pmv_ppd_ashrae` within 0.01 on solved cells;
    table within 0.02 K of direct above 0.15 m/s), lint, smoke test; office coarse run: lowest
    valid PMV at 1.2 m −1.70 ISO / −1.79 ASHRAE (was −3.5 / −3.2; study −0.99), out-of-range
    share 1.6 % ISO and 0.2 % ASHRAE in the occupied zone, 196 cells with the cooling effect
    filled in; page shows hatched out-of-range cells, ISO A/B/C, ASHRAE ±0.5, no share at 2.5 m,
    and old fixture runs still show their old cards
  - CE table on 200,000 cells: 0.22 s against 9.0 s direct
- [x] PR 3: solver fixes and convergence (C2, C3, C4, C5, C7, C9, C61)
- [x] PR 4: graded grid; GCI; uncertainty CLI (C6, C8, C71)
  - Checked: 249 unit tests (GCI against Celik et al. 2008 Table 1, all three columns), lint,
    OpenFOAM smoke test on the graded grid (sealed box within 0.1 K of analytic, energy within
    1 %), `checkMesh` OK, meeting room and office runs, page: graded grid overlay, slices and
    replay of old and new runs
  - Meeting room GCI (7.9 k / 17.9 k / 67.3 k cells): occupied temperature rise GCI_fine 3.2 %;
    occupied mean speed not in the asymptotic range (p 0.28, GCI 108 %); energy balance -2.5 %,
    -1.7 %, 0.0 % as the grid refines
  - Office GCI not run (fine grid about 400 k cells, hours on the laptop): run it on the EC2
    instance with `python -m simulation.case.grid_study office-level-6`
- [x] PR 4b: true 3D replay (C111 part, C112, C113, C114, C115, C116, C117)
  - Checked: 258 unit tests (volume file round trip within 0.01 K, sampling, writer, routes,
    old runs 404), lint, OpenFOAM smoke test (volumes per snapshot, final volume with every air
    cell), meeting room run (30 volumes + final = 2.1 MB), backfill of a format-3 run (4,440 cells
    match), page in headless Chromium with SwiftShader WebGL: every layer on in Comfort and Solve,
    camera presets, layers in the link, video export (206 KB WebM), old run greyed
- [x] PR 5: diffusers and fans; calibration (C14, C15, C16, C17, C18, C19, C68, C72); V6 and V11 data
  part (C69, part of C57)
  - Checked: 268 unit tests (momentum formula, box method throw constant, thrust sectors sum,
    speeds and reverse, bladeless body and jet thrust, fallback A, per-diffuser temperature,
    calibration formula), lint, smoke test, office run (peak 1.27 m/s at 1.2 m against the
    study's 1.08 m/s; energy -0.6 %), bladeless option B in a meeting room (jet and intake
    patches, jet at the intake's mean temperature 23.198 °C, energy -0.7 %)
  - V11: Buckle et al. 2026 averaged data fetched (`scripts/fetch_validation_data.py`, MD5
    checked) but the 14 configurations (fans on, speeds, positions) aren't in the CSV: they're in
    the paper (to get by hand), so the V11 case isn't built yet. V6: Liu et al. 2018 on Dryad now
    needs a login (401): download by hand
- [x] PR 6: heat split; walls and sun; per-point MRT and the new metrics (C10, C11, C12, C37; C13 n/a)
  - Checked: 281 unit tests (radiant shares, sun patch, envelope zones, solid angles add to 4 pi,
    half-space projected solid angle pi, warm window raises MRT, metric formulas by hand), lint,
    smoke test (V1 criterion), office: wall gain responds (opaque 118 W, glazing 437 W), air at
    1.2 m by the west wall 22.46 °C against 22.26 °C mid-room, energy +1.1 to +1.8 %, MRT
    22.0-39.3 °C (sun beam), mean ASHRAE PMV -0.66 (was -0.97), page MRT/operative/draught maps
- [x] PR 7: benchmark V2; turbulence decision on V2; `validation` marker (C56, C58, part of C57)
  - `simulation/validation.py` runs a case and compares its final volume with the measured lines;
    V2 (Annex 20, AAU XLS) in `validation/v2_annex20/`; results and plots in `validation/results/`
  - V2 worst-line RMS (u/u0): fine RNG 0.104, fine realizable 0.131, medium RNG 0.180, medium
    realizable 0.163; bar 0.1 (working value). RNG stays the default (C58, on V2 alone)
  - Fixes found by validation: wall-grille patches took a ceiling/floor row (fine-mesh worst 0.28
    before); small thrust fans diverged on coarse cells; T solver capped; MPI yield
  - Checked: 285 unit tests, lint, OpenFOAM smoke test, V2 on medium and fine with both models
  - V3–V5, V7, V12 not built: their data are in figures only (To get by hand)
- [x] PR 8: people, scalars, openings; door formulas; air curtains (C21–C28 but O3, C70, C78); V8, V9 not built
  - People: P1 box (radiant share to surfaces, PR 6), P2 bodies cut from the mesh with heat in
    the air around them (fall back to a box under two cells across), crowds by density with
    optional Darcy–Forchheimer drag (f = C_D a); per-person CO₂ and moisture
  - CO₂, age of air and moisture as `scalarTransport`; local RH into PMV; page maps and chips
  - Openings O1 (boundary on the opening) and O2 (meshed buffer, baffle, far-side boundary);
    exchange, net flow, heat, neutral plane and the door formula per opening; door heat in the
    energy check; infiltration in the instant estimate; doors in the editor and the views
  - Checked: 306 unit tests, lint, OpenFOAM: door box exchange 546 m³/h against the formula's
    476 (15 %), neutral plane 1.02 m on a 2 m door, energy 0.1 %; sealed box CO₂ at outdoor + G/Q
    within 5 %; bodies and crowd drag room (energy -0.3 %); air curtains; page (headless): CO₂,
    age, RH maps, door and air chips, old runs hide the new fields
  - Runs made reproducible (solver stops at 300 and 500 and restarts): two sealed-box runs gave
    identical histories; the three OpenFOAM tests pass (308 unit tests)
- [x] PR 9: checks, sweeps, minimum supply, fan-first, report, scenario matrices (C49–C53, C73, rest of C83)
  - Traffic lights per zone, diffuser, fan, opening and run, in the summary, a table and the 3D
    view; `target_room_c`; `simulation.sweep` (sweep files, minimum supply, fan-first); room
    file `matrix:`; **Run with and without fans**; sweeps panel; `GET /api/runs/<id>/report`
  - Checked: 336 unit tests (checks from fixture summaries, bisection on a mocked response,
    report for both fixture runs), lint, office fan-first pair in OpenFOAM (23.7 °C and 26.6 °C
    against targets 24 and 26.5), page (headless): checks table, report opens, sweeps panel,
    pair button for rooms with fans; report printed to PDF
  - Minimum supply not run on the office in CFD yet (five runs, about 40 min on the laptop)
- [x] PR 10: duct network; room model (levels, polygons, systems); equipment library; components; mid-size rooms; WBGT/UTCI (C20, C38 mid-size, C39, C40, C44, C81)
  - Duct network (Darcy–Weisbach, Haaland, fitting K, fan curve, damper balancing) setting each
    diffuser's flow; `systems:` (several units, own supply temperature and ducts); levels
    (slabs with voids), polygon obstacles with holes, walkable tiers, occupied zone from the
    floor under each cell; `library/` (Titus TMS 600 throws, TROX DLQ 600 A_k, a fan,
    four components) with `model:`; UTCI and indoor WBGT for `semi_outdoor` rooms; rooms
    office floor (50 × 30 m, two units), lecture theatre, data hall; throw test command
  - Checked: 373 unit tests, lint, the three OpenFOAM tests; OpenFOAM runs: office floor
    (509 k cells, -0.9 %, overfed diffusers 21.4 °C and 45 % draught against 25.7 °C and 24 %
    under starved ones), ducted Level 7 (+0.1 %), data hall (+9.2 %, unsteady: To verify);
    throw test fails (+82 to +180 % at 0.8 m/s, Plan changes); page (headless): polygons,
    slabs, per-unit duct table, office floor result maps, no console errors
  - Fixed on the way: Level 7's fans crashed on iteration 1 (start velocity), floor tiles
    flagged as dumping
- [x] PR 11: DXF import (C41); the editor was PR 1c
  - `simulation/import_dxf.py` (ezdxf): footprint, columns, obstacles, doors, voids, diffusers
    and returns by layer, library models from block names, `NAME`/`FLOW` attributes, a device
    list CSV, units from `$INSUNITS`; writes commented YAML for review. CLI, `POST
    /api/rooms/import-dxf`, and **Load room file…** takes `.dxf`. Sample plan
    `rooms/plans/sample-office.dxf` (written by `scripts/make_sample_plan.py`, invented)
  - Checked: unit tests (sample plan becomes the expected room, device list, metres, custom
    layers, voids, errors, the endpoint), lint, page (headless): the sample plan loads and
    opens in Edit room
- [x] PR 12: measurement, ranks from scaling, core-sharing queue, memory guard, warm starts (C60, C62–C65, C67 in part; C75, C76 evaluations open)
  - `simulation/case/resources.py` (psutil monitor, guard, out-of-memory message);
    `simulation/case/warm_start.py` (mesh signature, field seeding); `--warm-start`; sweeps
    chain warm starts; queue runs side by side; one rank per 10,000 cells
  - Checked: unit tests (guard, OOM message, monitor, warm seeding and signature, queue core
    sharing), lint; OpenFOAM: office at 1/2/4/8 ranks, cold against warm `peak` (1.3x,
    0.06 K), data hall memory per cell
- [x] PR 13: airport rooms, `facility` preset, stratification; V10 not built (no inputs)
  - Five halls (departure hall, check-in zone, baggage reclaim, train concourse, mall atrium),
    `facility` preset with a cell budget and estimate of memory and hours, tall-room slices,
    `stratification` in the summary, Facility mesh button, Terraform facility instance and
    `deploy/run-facility.sh` (not applied)
  - Checked: unit tests (budget refusal, departure hall memory, stratification, tall slices),
    lint, terraform validate/fmt; OpenFOAM: check-in zone (332k cells, +1.1 %, 1.7 K roof over
    occupied) and atrium (599k, +12.3 %, unsteady, 4.3 K) on 8 ranks
- [x] PR 14: terminal network (level A) and drill-down (level B) (C45, C46, C77)
  - `simulation/terminal.py` (terminal files, pairing, systems, scenarios),
    `simulation/terminal_network.py` (zones, strip-integrated openings, Newton, CO2, drill
    results, fan surface convection), `simulation/terminal_drill.py` (drill room, coupling,
    CLI); per-opening outside air (`outside_c`, `outside_co2_ppm`, `outside_pressure_pa`);
    `/terminal` page and `/api/terminals`; the demo terminal (12 spaces, 3 new rooms)
  - Checked: unit tests (door against the exchange formula, pressure orifice, stack effect,
    load balance, 50 spaces under a second, loader errors, drill rooms, API), lint, page
    (headless: recolouring, sliders, drill button, phone width, dark); OpenFOAM: tests, door
    example re-measured, arrival hall drill-down (two passes, 0.6 K)
- [x] PR 15: whole terminal in one CFD case; cluster code and Terraform, not applied (C47, C48)
  - `simulation/terminal_case.py` (union outline, partitions with gaps, regions, levels,
    external walls rescaled; plan/write/compare/request), `simulation/cluster.py` (nodes,
    hours, memory, cost); `partitions` and `regions` in rooms; restart files and `--resume`;
    speed of cluster hooks; solver image in every summary; `deploy/cluster/` (Terraform,
    ParallelCluster template, Slurm job, `run-terminal.sh`); the page's whole-terminal panel
  - Checked: unit tests (union, partitions, demo merge, air cells, plan, restart interval,
    solver command, budget and node memory, routes), lint, terraform validate/fmt, template
    renders, page (headless); OpenFOAM: two rooms as one case (within 0.8 K of the network,
    -2.2 %), killed at 775 and resumed from 700 to the end
- [x] PR 16: transient doors (O3), calibration and POD surrogate (rest of C27, C54, C55; C74 waits for data)
  - `simulation/case/transient_doors.py` (two meshes, door rows, per-cycle formula),
    `simulation/calibration.py` (sensor CSV, comparison, Gauss-Newton with CFD, scenario
    line), `simulation/surrogate.py` (POD, RBF, leave-one-out, preview in the estimate)
  - Checked: unit tests (segments, row history, sensors, synthetic calibration, surrogate on
    synthetic fields, preview), lint; OpenFOAM: door cycles on the test box, calibration of the
    meeting room against a CFD stand-in, nine-run surrogate sweep scored by leave-one-out
- [x] PR 17: aircraft cabin sections (C86-C93; A1-A4 wait for digitised figures)
  - `kind: cabin`, `section`, `periodic` (cyclic ends), `simulation/air_properties.py` and
    `cabin_pressure_kpa` through loads, case and energy checks; gaspers; per-seat results and
    ASHRAE 161 checks; cabin templates and `rooms/cabin-narrow-body.yaml`; crevice and stray
    pocket removal; devices face the lining's air side
  - Checked: unit tests (air properties, cabin rules, section cells, crevices, cyclic patches,
    thinner air, gaspers, cabin checks), lint; OpenFOAM: narrow-body section in cruise
    (+1.0 %, two vortices), all OpenFOAM tests
- [x] PR 18: aircraft at the gate: pull-down, PCA sizing, gate snapshots, aircraft in the terminal (C94-C96; A5)
  - `simulation/cabin_pulldown.py` (lumped model, `pca_needed`, snapshots, `--cfd`); lining
    and floor heat sources in the cabin templates; jet bridge, aircraft and boarding gate in
    the demo terminal with a `pca` system and `pca-warm` scenario
  - Checked: unit tests (the paper's cool-down, energy conserved, PCA sizing, snapshot
    scenarios, aircraft-bridge-gate network), lint; OpenFOAM: snapshots at 5 and 30 minutes
    (exhaust within 0.25 K of the model)
- [x] PR 19: buses and train cars, doors at stops, routes (C98 bus/train, C99, C102-C104, C107; B2-B6 wait)
  - `kind: bus` / `train_car`; city bus (Michigan bus) and MRT car templates from
    `scripts/vehicle_templates.py`; vehicle checks (neutral 24.6 °C, 0.5 m/s);
    `simulation/route.py` and sample routes; multi-door cycles
  - Checked: unit tests (templates, route steady state and CO2, hot and cool platforms,
    route files, vehicle checks), lint; OpenFOAM: bus at a stop (+0.2 %), a two-door cycle,
    all OpenFOAM tests
- [x] PR 20: cars, the sun through glass, speed, equivalent temperature (C98 car, C100, C101, C105, C106; B1 waits; vehicle pull-down not built)
  - `kind: car` with `body` cuts and `glazing` panels; `simulation/solar.py` (ray trace);
    speed-dependent outside coefficient; `simulation/equivalent_temperature.py` (virtual
    sensor, Rolle's votes); per-segment results and checks; the small-car template
  - Checked: unit tests (skylight beam, slanting sun, people, body cuts, car sun, speed,
    equivalent temperature), lint; OpenFOAM: the car parked in the sun, all OpenFOAM tests
