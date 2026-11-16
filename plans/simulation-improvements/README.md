# Simulation improvements

A plan to make the hybrid cooling simulator right, then bigger. It builds on the
[first plan](../hybrid-cooling-simulation/README.md) and the code on `main` at `0d0e855`.

**Right:** check every part of the method against the research literature, standards and
commercial practice, and fix what doesn't hold up: how diffusers and fans push air, how heat
from people and lights reaches the air, how convergence is judged, how comfort is scored.

**Bigger:** people as bodies and crowds, open doors, larger facilities up to an airport terminal
(fast network model, CFD of chosen spaces, and a whole-terminal CFD run on a cluster), design
answers (checks, sweeps, reports), and the speed to run them.

Two constraints hold throughout: **every run, old or new, keeps its six-step replay**
([11](11-replay.md)), and every change says which finding caused it
([below](#changes-and-the-findings-behind-them)).

## Start here (for the agent building this)

This section is written for an agent picking the plan up in a new session with no memory of how it
was made. Read it first.

**State on 2026-11-17.** Plan only; nothing is built. The repo is at `main` `0d0e855` ("Initial
commit: ACMV cooling simulator"). `plans/simulation-improvements/` and `references/` are new and
**not committed**. A `.venv` was created by `uv` during research (git-ignored). All 14 decisions
below are made (the user chose every recommendation; decision 15 was added with parts 14–15 and
follows the same rule).

**Read, in this order:**

1. `README.md` and `how-it-works.md` at the repo root: what the demo does today and how.
2. This README: findings, the changes table, decisions.
3. [11](11-replay.md) (the replay constraint applies to every PR).
4. [13](13-rollout.md) for the PR order, then the part for the PR you're on, and its wireframe in
   [16](16-wireframes.md).
5. `repo-notes.md` for conventions.

**The repo.** Python 3.14 with `uv`; FastAPI, Pydantic v2, numpy, pythermalcomfort **4.8.1**
(locked); OpenFOAM **v2512** in the Docker image `opencfd/openfoam-run:2512` (arm64 and x86-64).
Code in `simulation/` (room model, loads, energy balance, comfort) and `simulation/case/` (OpenFOAM
case writer, mesh, solve, post-processing); `main.py` (FastAPI) and `index.html` (single page,
three.js from a CDN); rooms in `rooms/*.json`; tests mirror the code under `tests/`.

**Conventions** (from `repo-notes.md`, `ruff.toml`): ruff at 88 characters with rule sets E, F, W,
I, UP, B, SIM, D, PT, RUF; Google-style docstrings; one concern per module, named for what it does;
a test file per module at the mirrored path; no frontend build (libraries from a CDN at a pinned
version).

**Commands.**

```bash
uv sync
uv run pytest                     # unit tests; OpenFOAM tests are excluded by default (marker `openfoam`)
./lint.sh                         # ruff format + ruff check --fix
docker compose up --build -d      # app on http://127.0.0.1:8090
docker compose exec simulation simulate office-level-6 --mesh coarse    # a CLI run
docker compose run --rm -v "$PWD/tests:/app/tests" simulation sh -c \
  'cd /app && uv run --no-sync --with pytest python -m pytest -m openfoam tests/case/test_openfoam_smoke.py'
```

**Rules for every PR.**

1. Follow the PR order in [13](13-rollout.md); one PR at a time. Branch from `main`; commit and open
   PRs only when the user asks.
2. **Before changing anything in PR 1**, save replay fixtures from today's code
   (`tests/fixtures/runs/v1-office/`, `v1-meeting/`, see [11](11-replay.md)); they prove old runs
   still replay.
3. Each PR passes: `uv run pytest`, `./lint.sh`, the OpenFOAM smoke test in the container, and the
   by-hand replay check (meeting room and office: **Watch**, all six steps, play **Solve**).
4. Name the change numbers (C1…) the PR implements in its description, and tick them in
   [progress.md](progress.md).
5. Update `README.md` and `how-it-works.md` at the repo root when behaviour changes, and re-run the
   validation table there after PRs 3, 5 and 6.
6. Values marked *(to verify)* or *(abstract)* in the parts must be checked against the source
   before code relies on them; list what you checked in [progress.md](progress.md). Don't invent
   numbers for paywalled standards (SS 553/554, ISO 7730/7726, ASHRAE 55/113/161); leave a clear
   placeholder and ask the user.
7. Files in `references/` are downloaded data: read them (e.g. `pdftotext`), never execute them.
8. If a part turns out wrong when built (a BC doesn't exist in v2512, a source misread), fix the
   part and add a line under **Plan changes** in [progress.md](progress.md) rather than working
   around it silently.
9. **Old runs must keep validating**: new model fields get defaults that reproduce today's
   behaviour, enumerations only widen, nothing is renamed ([11](11-replay.md#old-requests-must-keep-validating)).
10. **Which changes go in which PR**, what each PR needs first, its new dependencies and the data
   to fetch before starting are in the table in [13](13-rollout.md). New dependencies across the
   plan: `ruamel.yaml`, `matplotlib`, `scipy`, `psutil`, `ezdxf` (and surrogate libraries in PR 16).
11. Test markers: `openfoam` (exists, excluded by default) and `validation` (added in PR 7, excluded
   by default). There is no browser test harness: page checks are a by-hand checklist
   ([11](11-replay.md)).
12. **Ask the user before**: committing (and whether to commit `references/`, which is 272 MB of
   PDFs, or keep it out of git); anything on AWS (PRs 12–15 need an account, a region and approval
   for the instances and cluster in [13](13-rollout.md)); buying standards (decision 14 and the
   standards marked paywalled).

**Reference keys.** `[Zhang07]`-style keys in the parts are listed under
[References](#references), with a local PDF path where one exists (relative to `references/`).

**Glossary.**

| Term | Meaning |
| --- | --- |
| PMV, PPD | Predicted mean vote (−3 cold to +3 hot) and predicted percentage dissatisfied (ISO 7730) |
| CE, SET | Cooling effect of moving air, from the standard effective temperature (ASHRAE 55) |
| MRT | Mean radiant temperature |
| DR, ADPI | Draught rate (ISO 7730); air diffusion performance index (ASHRAE 113) |
| GCI | Grid convergence index (Celik et al. 2008) |
| Momentum / box method | Ways to represent a diffuser that the grid can't resolve ([04](04-devices.md)) |
| P0–P3 | Levels of detail for people ([05](05-people-and-openings.md)) |
| O1–O3 | Levels of detail for openings ([05](05-people-and-openings.md)) |
| Levels A, B, C | Terminal network, drill-down CFD, whole-terminal CFD ([08](08-terminal.md)) |
| PCA | Pre-conditioned air supplied to a parked aircraft from the ground ([14](14-aircraft.md)) |
| V1–V12, A1–A5, B1–B6 | Validation cases ([10](10-validation.md), [14](14-aircraft.md), [15](15-vehicles.md)) |
| T_eq | Equivalent temperature per body segment (ISO 14505-2, SAE J2234) ([15](15-vehicles.md)) |
| C1…C117 | Rows of the changes table below |

## Scope

| Part | What |
| --- | --- |
| [01](01-room-files.md) | Room files in YAML: templates, patterns, components, variables, named scenarios, live 3D preview and a room editor |
| [02](02-mesh-and-solver.md) | Solver fixes, graded structured grid, convergence, grid convergence index |
| [03](03-heat-and-envelope.md) | Convective/radiant split of heat gains; walls, glazing and sun as surfaces |
| [04](04-devices.md) | Diffusers by the momentum and box methods; fans by thrust; duct network |
| [05](05-people-and-openings.md) | People at several levels of detail; CO₂, age of air, moisture; openings and doors |
| [06](06-comfort.md) | Comfort fixes, per-point radiant temperature, draught, ΔT, ADPI and more |
| [07](07-facilities.md) | Large rooms, equipment library, DXF import, facility-size runs |
| [08](08-terminal.md) | Whole terminal: network, drill-down CFD, whole-terminal CFD on a cluster |
| [09](09-design-tools.md) | Traffic-light checks, sweeps, minimum supply, report, calibration, surrogate |
| [10](10-validation.md) | Benchmarks with measured data and acceptance numbers |
| [11](11-replay.md) | Keeping the replay working; format versions |
| [12](12-performance.md) | Making runs faster and keeping memory in bounds |
| [13](13-rollout.md) | PRs, environments, cost, undoing it |
| [14](14-aircraft.md) | Aircraft: cabin sections, and aircraft at the gate on pre-conditioned air |
| [15](15-vehicles.md) | Cars, buses and trains: cabins, sun through glazing, doors at stops, equivalent temperature |
| [16](16-wireframes.md) | Wireframes of the page: main view, room builder, solve, sweeps, hall, terminal, aircraft, vehicles, report, phone, 3D replay |
| [17](17-3d-replay.md) | True 3D replay: every air cell recorded at each snapshot (level of detail for huge rooms); stacked slices, temperature surfaces, streamlines, particles, points, clip plane, video export |

Progress: [progress.md](progress.md).

**Not in scope:** radiation solved in the CFD (`fvDOM`), moving people, hinged doors on moving
meshes, condensation, liquid or data-centre liquid cooling, and pull-down or daily-cycle transients
of **rooms** (pull-down of aircraft and vehicle cabins is in [14](14-aircraft.md) and [15](15-vehicles.md)).
Each is noted where it would fit.

## Findings

Research done on 2026-11-17: the six sources the user gave (in [references/](../../references/README.md)),
then five literature reviews (solver numerics; supply devices and fans; comfort maths; people and
openings; recent papers 2022–2026 including arXiv; aircraft cabins) and one review of commercial
tools. Claims each review checked
in full text are cited plainly; claims from abstracts only, or recalled, are marked *(abstract)* or
*(to verify)* in the parts.

### 1. Where the demo stands against the consultant's study

| | Megagenix study [MGX-R] | Demo now | Cause |
| --- | --- | --- | --- |
| Highest speed at 1.2 m | 1.08 m/s | 2.6 m/s in fan jets | Fans fix flow, not thrust (finding 3) |
| Lowest PMV at 1.2 m | −0.99 | −3.5 plain, −3.2 adjusted | Fan jets, and PMV outside its valid speed range (finding 5) |
| Mesh | 1.3 M cells, refined near objects | 4 k–130 k uniform cubes | No local refinement |
| Envelope | External domain at 33 °C | Fixed heat source beside the wall | Doesn't respond to the air |
| People | Heated body surfaces | Heat spread in the air in a box | No body, no plume split |

### 2. The solver is mostly sound; six settings need changing

Boussinesq, RNG k-ε, the schemes and inlet turbulence hold up [Zhang07, Chen09, OF-hotRoom].
Needing change: OpenFOAM's RNG k-ε lacks the buoyancy production term [OF-bTS]; relaxation is
heavy enough to fake convergence; convergence criteria are three times looser than the guideline
(3 % vs 1 % energy) [ChenSrebric02]; there is no formal grid study [Celik08]; pressure-only returns
let buoyancy pick the return split [OF-prgh]; and wall functions sit in the buffer layer in still
zones [Chen21]. Details in [02](02-mesh-and-solver.md).

### 3. Devices get mass right and momentum wrong

Momentum sets throw and occupied-zone speed [Nielsen92]. Ceiling diffusers spread flow over the
gross face, so momentum is 2–4× too low [SrebricChen02, Zhang09]. Fans hold velocity in a disc, so
downstream speed depends on the disc size drawn; a fixed-thrust model matched measurements better
than resolved blades [Babich17, Babich22]. Ducts don't split evenly: the first of four outlets got
12 % instead of 25 % [MED]. Details in [04](04-devices.md).

### 4. All heat goes into the air, but most of it is radiant

People are about 70 % radiant [ASHRAE-RTS, Brohus96, Srebric07], so plumes are 2–3× too strong.
The total balance is still right with adiabatic walls. Details in [03](03-heat-and-envelope.md).

### 5. Comfort maths is right except one bug and how results are reported

Checked against pythermalcomfort 4.8.1 source [PTC]: adjusted PMV scores still cells at 0.1 m/s
(bug); cells above 1 m/s (ISO) or 2 m/s (ASHRAE) are outside the models; per-height cards also show a comfort share for the 2.5 m slice, which is
in the occupied share; ±1 is not a standard category; one room-wide radiant temperature hides
warm windows [Awbi92]. Singapore offices dress at about 0.7 clo, not 0.5 [Schiavon17]; SS 553:2026
adds elevated air speed allowances whose values aren't public. Details in [06](06-comfort.md).

### 6. People and doors have well-established simple models

A heated box predicts the main flow around a person [Brohus96]. CO₂ and moisture per person are
tabulated [Persily17]. Door exchange follows Q = (C_d/3)·W·√(g′H³) with C_d ≈ 0.6
[LaneSerff87, Steckler82, KielWilson89]; sliding doors let through far less than hinged [Tang13].
Coupled multizone–CFD works best exchanging pressures [WangChen07]. Details in
[05](05-people-and-openings.md).

### 7. Commercial tools: what to copy

Fast reduced models ahead of full CFD (Schneider, Ansys Discovery), libraries of real equipment
(Cadence, FloVENT, Mitsubishi Electric), per-object pass/fail checks and one-click reports
(Schneider, Cadence), calibration to sensors (Cadence, NTU Kalibre), CFD snapshots driven by an
energy model's airflow network (IES VE, DesignBuilder), and OpenFOAM in the cloud as a product (Big
Ass Fans' SpecLab, built by CFD Direct). Don't copy: undisclosed solvers, seat pricing (Schneider's
IT Design CFD lists at about US$7,000/month), or PMV without an elevated-air-speed correction
(SimScale). Schneider's own validation shows fast potential-flow modes miss peak temperatures, so
our fast modes are labelled indicative [IND, VanGilder].

### 8. Recent research (2022–2026)

A review of 2022–2026 papers, including arXiv, mostly confirms the plan and adds these:

- **Fans with a raised setpoint are the Singapore reference case.** A Singapore zero-energy office
  at 26.5 °C with fans used 32 % less cooling energy than at 24 °C without, with no loss of
  satisfaction and fewer overcooling complaints [Kent23]; a recent review argues for "fan-first"
  cooling [Tartarini26]. Tuning fan speed and setpoint together beats setpoint alone [ZhangN23].
- **A Singapore multi-fan dataset now exists:** six 1.32 m ceiling fans, hot-wire grid at 0.1, 0.6,
  1.1 and 1.7 m, 14 configurations [Buckle26]. Best validation set for our fan model.
- **The thrust fan model needs swirl, a hub, and calibration per speed step:** axial 55 and swirl
  8 N/m³ on a ring 0.3 m below the ceiling; under 4 h against about 9 days for resolved blades
  [Babich22].
- **Open doors: mesh into the adjoining space, not a boundary on the door plane.** The door
  boundary dominated the error; turbulence models differed little [Singh25].
- **Boundary conditions dominate uncertainty**: floor-averaged temperature within 0.3 °C once
  surface temperatures were right [ChenGorle22]; grid checks are rarely reported and a third of
  validations are qualitative only [Hajdukiewicz24]; measured diffuser flows in terminals were off by
  10–34 % [Soultanzadeh25].
- **Simple bodies are enough for room-scale comfort** [Zasimova23]; porous volumetric heat sources
  reproduce plumes at 70 % less cost [Mateus24].
- **Surrogates on voxel grids** reach about 10 % field error at 10⁴–10⁵× speed [BIAN25, Sarkar25];
  our uniform or graded structured grid suits Fourier neural operators and 3D U-Nets [Ding25];
  per-device "component" models aggregate well [WangS25]. An OpenFOAM-based fast solver
  (impulse-based fluid dynamics) beat fast fluid dynamics on coarse grids [Lee26].
- **GPU LES is feasible as a verification tier**: a 580 m³ lecture hall at 7.1 M cells on one GPU
  in under 24 h [Leuenberger24]; well-mixed air-change rates differed 75–150 % from CFD [Korhonen22].
- **pythermalcomfort 4.8.x** returns pass/fail outputs as floats and handles NaN cells per cell;
  v4.7 fixed a SET discontinuity [PTC-CL]. The project already pins 4.8.1.

Gaps: no 2022+ peer-reviewed CFD of bladeless fans with comfort, crowds of manikins, air curtains,
or multizone–CFD coupling.

### 9. Aircraft cabins and aircraft at the gate

Cabins are simulated as a section of 4–10 seat rows [ZhangZ09, Lange22]. Slot diffusers can't be
resolved and are modelled as momentum-matched strips [Liu12a, Liu13]. Cabin air at 2,440 m is about
0.89 kg/m³, so the same watts heat it about 35 % more than at sea level [NRC02]. RNG k-ε is fine in
an empty cabin but fails in places when occupied [Liu13]. ASHRAE 161 sets cabin limits on top of
ASHRAE 55 [NASEM26]. At the gate in hot climates, PCA can be undersized: an A380 in the UAE stayed at
31 °C [Aranjo12]. Details in [14](14-aircraft.md).

### 10. Cars, buses and trains

Glazing brings 50–75 % of a car's heat gain and sun falls directly on occupants [Zhou19], so
vehicles need solar on surfaces and people, which the Boussinesq solver doesn't model: a ray cast
of the sun through glazing fills the gap. Buses and trains open doors at every stop (a 20 s / 120 s
cycle in an electric-bus study [Ravindra20]); Singapore's underground stations have screen doors at
about 25 °C, elevated ones are open at 30–34 °C [MOT24]. PMV is weak in non-uniform, transient
cabins; the industry uses equivalent temperature per body segment [Hintea14, ISO14505]. Details in
[15](15-vehicles.md).

## Changes and the findings behind them

Every change in the parts, with the finding that caused it. **New** = not in the code today;
**Modified** = changes existing behaviour; **Removed** = deleted. Keys refer to
[References](#references); "User" = asked for by the user.

| # | Change | Type | Part | Finding | Source |
| --- | --- | --- | --- | --- | --- |
| C1 | Room, terminal, scenario and sweep files in YAML with a JSON Schema; JSON still accepted on upload | Modified | 01 | Hand-written JSON is verbose and can't carry comments on assumptions | User |
| C2 | Buoyancy production in k-ε (`buoyancyTurbSource`) | New | 02 | OpenFOAM's RNG k-ε omits G_B; the validated RNG included it | [Zhang07, OF-bTS] |
| C3 | SIMPLEC, p_rgh 0.7 / U 0.5, momentum predictor on, after the source ramp | Modified | 02 | Heavy under-relaxation can give false convergence | [ChenSrebric02, OF-hotRoom] |
| C4 | Convergence: energy 1 %, mass 0.1 %, occupied-zone point monitors steady | Modified | 02 | Today's 3 % / 0.5 K is looser than the guideline | [ChenSrebric02, Celik08] |
| C5 | Field averaging when monitors oscillate; flag unsteady runs | New | 02 | Buoyant rooms oscillate; average over stationary iterations | [Ramponi12, Blocken15] |
| C6 | Three-grid GCI with fixed quantities; equal watts on every grid | New | 02 | Informal coarse/medium comparison is insufficient | [Celik08, SørensenNielsen03] |
| C7 | Design flow on all returns but one | Modified | 02 | Pressure-only returns let buoyancy decide the split | [OF-prgh] |
| C8 | Graded structured grid; region-based presets; k/ε second-order after start-up | Modified | 02 | Diffusers need 4–6 cells; local refinement is standard practice | [SrebricChen02, BT, Liu09, Zhang07] |
| C9 | y+ report; realizable k-ε option; inlet mixing length 0.1 × neck | New / Modified | 02 | Wall functions in the buffer layer; model choice to be tested; inlet l scales with size | [Chen21, Zhang07, Nielsen90] |
| C10 | Convective/radiant split per source; radiant share on surfaces | Modified | 03 | People ~70 % radiant; plumes 2–3× too strong | [ASHRAE-RTS, Jiang-AIVC, Brohus96, Srebric07] |
| C11 | External walls and glazing as heat-transfer patches to outdoors | Modified | 03 | Wall gain fixed before the run; study used an external domain | [MGX-R, OF-hotRoom] |
| C12 | Sun as heat flux on a floor patch | Modified | 03 | Solar is radiant and lands on surfaces | [Arens15] |
| C13 | `alphatJayatillekeWallFunction` on heat-carrying walls | Modified | 03 | Needed once walls carry heat | [OF-hotRoom] |
| C14 | Momentum method for diffusers with catalogue effective area | Modified | 04 | Gross-area inlet gives 2–4× too little momentum | [SrebricChen02, Nielsen92, Zhang09, ChenMoser91] |
| C15 | Box method for slots, nozzles and coarse grids | New | 04 | Momentum method fails for slots; coarse grids can't hold the jet | [Nielsen92, Huo00, SrebricChen02] |
| C16 | Supply kinds, discharge angle, throw data | New | 04 | Consultants analyse UFAD, ceiling, flow-bar; vents with angles | [BT, BIAN25, ZhouHaghighat07, Lee09] |
| C17 | Fans as fixed thrust (actuator disc/ring), calibrated from measured speed | Modified | 04 | Fixed velocity makes speed depend on drawn disc size; thrust model matches measurements | [Babich17, Babich22, Hussein94] |
| C18 | Bladeless fan as body with intake/jet pair plus thrust | New | 04 | Marketed flow is entrained air; study's "inlet/outlet pair" | [MGX-R, Jafari16] |
| C19 | HVLS fan kind | New | 04 | The consultant's page names HVLS fans | [MGX-W] |
| C20 | 1D duct network sets diffuser flows | New | 04 | Ducts split unevenly (12 % vs 25 %); 1D where flow is simple | [MED, TAK23] |
| C21 | People levels P1 (split) and P2 (bodies cut out) | New | 05 | Box adequate for room flow; bodies for local comfort | [Brohus96, GaoNiu05] |
| C22 | Crowds by density, optional drag | New | 05 | Airport zones; densities by level of service | [IATA-ADRM] (drag unvalidated) |
| C23 | Moving people left out | — | 05 | Walking disturbance recovers quickly; matters only for exposure | [Shih07, Saarinen15, Zheng23] |
| C24 | CO₂ and age of air as scalars | New | 05 | Air quality per occupant; generation rates | [BIAN25, Persily17] |
| C25 | Moisture scalar, local RH into PMV | New | 05 | One RH per room ignores occupant moisture | ASHRAE Fundamentals |
| C26 | Openings to outdoors or neighbours (O1, O2) | New | 05 | Concourses and doors aren't sealed | [OF-prgh] |
| C27 | Door formulas; infiltration in the estimate; transient doors (O3) | New | 05 | Exchange formulas with C_d ≈ 0.6; sliding vs hinged | [LaneSerff87, Steckler82, KielWilson89, Tang13, Kalliomaki] |
| C28 | Air curtains | New | 05 | Entrance protection, scored by effectiveness | [FrankLinden14] |
| C29 | Adjusted PMV only uses 0.1 m/s where CE > 0 | Modified (bug) | 06 | Still cells were scored at 0.1 m/s | [PTC] |
| C30 | Adjusted PMV labelled ASHRAE 55-2023; computed in-house with `pmv_ppd_ashrae`'s rule, checked against `pmv_ppd_ashrae` in tests | Modified | 06 | CE method is ASHRAE's, not ISO's | [ASHRAE55, PTC] |
| C31 | Elevated air speed threshold 0.1 m/s | — (kept) | 06 | Confirmed by Addendum c | [ASHRAE55-c] |
| C32 | Count cells where CE fails | New | 06 | Failures return 0 silently | [PTC] |
| C33 | Validity mask and out-of-range share | New | 06 | Fan jets exceed ISO (1 m/s) and ASHRAE (2 m/s) limits | [ISO7730, PTC] |
| C34 | No comfort share shown for slices above the occupied zone (2.5 m); the occupied share stays volume-based (0.1–1.8 m) | Modified | 06 | 2.5 m is above the occupied zone | [ISO7730] |
| C35 | Report ISO categories A/B/C and ±0.5 | Modified | 06 | ±1 is not a standard category | [ISO7730] |
| C36 | Office default 0.7 clo | Modified | 06 | Singapore office attire | [Schiavon17] |
| C37 | Per-point MRT, SolarCal, DR, ΔT, floor, asymmetry, operative T, SET, ADPI; Singapore limits | New | 06 | Room-wide MRT hides windows; standards' local discomfort metrics; commercial tools report them | [Awbi92, ISO7726, Arens15, ASHRAE113, Lipczynska18, IND] |
| C38 | Library rooms up to an airport departure hall | New | 07 | Bigger, realistic facilities; terminal practice | User; [Liu09, Gowreesunker13] |
| C39 | Levels, voids, polygons, systems, named scenarios | New | 07 | Needed by large facilities | User |
| C40 | Vendor-neutral equipment library with throw tests | New | 07 | Commercial tools win on real equipment data | [IND] |
| C41 | DXF import, room editor, later IFC | New | 07 | Hand-writing a terminal is impractical | User; [IND] |
| C42 | `facility` preset with cell budget; bigger instances per run | New | 07 | Published terminals ~3 M cells with local refinement | [Liu09] |
| C43 | Viewer tiles and tall-space slices | New | 07 | 150 m halls overwhelm today's slices | — |
| C44 | WBGT / UTCI for semi-outdoor zones | New | 07 | Commercial tools offer them for open spaces | [IND] |
| C45 | Terminal network model (level A) | New | 08 | Cheap model where flow is simple; CONTAM-style | [TAK23, WangChen07] |
| C46 | Drill-down CFD with network boundaries, coupled by pressure | New | 08 | Pressure exchange most stable; IES/DesignBuilder snapshots | [WangChen07, Wang10, IND] |
| C47 | Whole-terminal CFD on a cluster (level C) | New | 08 | The full picture, accepting long runs | User |
| C48 | Versioned solver images per release | New | 08 | Reproducible old runs, as SpecLab does | [IND] |
| C49 | Traffic-light checks per object and zone | New | 09 | Schneider Cooling check; Cadence go/no-go | [IND] |
| C50 | Sweeps and minimum-supply finder | New | 09 | The study's deliverable is "supply can be reduced"; supply optimisation | [MGX-R, BIAN25] |
| C51 | With/without fans pair | New | 09 | The hybrid-cooling question | [IND] |
| C52 | One-click report | New | 09 | Consultant's deliverable; commercial reports | [MGX-R, IND] |
| C53 | Publish solver settings, mesh, GCI, validation in every report | New | 09 | Trust; required reporting | [ChenSrebric02, IND] |
| C54 | Calibration against sensor data | New | 09 | Calibrated twins reach ~0.8 °C error | [IND, Kalibre20] |
| C55 | Surrogate (POD first, neural operator if needed) | New | 09 | 250,000× faster than CFD in the classroom study | [BIAN25, IND] |
| C56 | Benchmarks V2–V5 with measured data | New | 10 | Validation is a minimum requirement | [ChenSrebric02, SørensenNielsen03, Nielsen90, Zhang07, Wang09, Chen98] |
| C57 | Fan, door, plume and terminal datasets V6–V10 | New | 10 | Open measured data exists | [Liu18, Gao17, Chen20, Steckler82, Sankaran24, Liu09] |
| C58 | Default turbulence model decided by benchmarks | New | 10 | Results differ by case (RNG best overall; worst for transitional jets) | [Zhang07, vanHooff13] |
| C59 | Replay kept for every run; format versions; replay fixtures | New | 11 | Requirement | User |
| C60 | Profile before optimising; baseline table | New | 12 | — | — |
| C61 | Relaxation schedule (low during ramp, then raised) | Modified | 12 | Faster and less prone to false convergence | [ChenSrebric02] |
| C62 | Warm starts and mesh sequencing (`mapFields`) | New | 12 | Fine and facility runs take thousands of iterations; scenario changes restart from scratch | — |
| C63 | GAMG tuning, mixed precision, GPU linear solvers for large cases | New | 12 | GPU solvers in commercial CFD | [IND] |
| C64 | Ranks from measured scaling; concurrent runs for sweeps | Modified | 12 | One rank per 2,000 cells is a guess | — |
| C65 | Binary output, probe budget, mesh cache | Modified | 12 | ASCII output and unbounded probes today | — |
| C66 | Cooling-effect lookup table; fast modes labelled indicative | New | 12 | CE ~1 s per 20,000 cells; fast modes miss peaks | [PTC, IND, VanGilder] |
| C67 | Memory: measure peak per stage, chunk Python steps, parallel mesh tools, no reconstruct for level C, memory guard and plain out-of-memory status | New | 12 | Large rooms run out of memory before time; today an oversized run is killed with no message | User |

Added from the recent-papers review (finding 8):

| # | Change | Type | Part | Finding | Source |
| --- | --- | --- | --- | --- | --- |
| C68 | Fan source with swirl and a blocked hub; thrust calibrated per speed step; HVLS up and down as separate sources | Modified | 04 | Implicit ring model with swirl matched data; one momentum value per speed | [Babich22, Yang23] |
| C69 | Validation case V11: Singapore six-fan office array | New | 10 | Multi-fan, Singapore, at our grid scale | [Buckle26] |
| C70 | Doors default to a meshed buffer volume beyond the opening (O2), O1 only for big open sides | Modified | 05 | Door-plane boundary dominated the error | [Singh25] |
| C71 | Uncertainty bands: sample uncertain boundary values (surface temperatures, diffuser flows ±30 % in terminals) | New | 02, 10 | Boundary conditions dominate CFD uncertainty | [ChenGorle22, Soultanzadeh25, Hajdukiewicz24] |
| C72 | Per-diffuser supply temperature and flow (no single uniform supply) | Modified | 04 | Terminal vents differ widely in measured T and V | [Yan24, Soultanzadeh25] |
| C73 | "Fan-first" preset: 24 °C without fans vs 26.5 °C with fans, reporting energy and SET difference; setpoint × fan-speed sweep | New | 09 | 32 % cooling saving in a Singapore office; joint tuning beats setpoint alone | [Kent23, Tartarini26, ZhangN23] |
| C74 | Surrogate as a 3D FNO / U-Net on the structured grid, per-device components; benchmark on BEAR-CFD; shown as a preview with "confirm with CFD" | Modified | 09 | ~10 % field error, 10⁴–10⁵× faster; structured grids suit FNOs | [BIAN25, Sarkar25, Ding25, WangS25] |
| C75 | Fast preview solver: impulse-based fluid dynamics in OpenFOAM (evaluate) | New | 12 | Faster and more accurate than FFD on coarse grids | [Lee26] |
| C76 | GPU LES verification tier for critical zones (evaluate) | New | 10, 12 | 7.1 M cells on one GPU in under a day | [Leuenberger24, Korhonen22] |
| C77 | Network model uses CFD age of air and fan-dependent surface convection where available | Modified | 08 | Well-mixed ACH off by 75–150 %; fans raise surface heat transfer ~47 % | [Korhonen22, Solmaz26] |
| C78 | People as porous volumetric heated blocks is an accepted middle level | — (confirms C21) | 05 | Plume reproduced at 70 % less cost; shape matters only near the body | [Mateus24, Zasimova23] |

Added for building and varying rooms easily (user request):

| # | Change | Type | Part | Finding | Source |
| --- | --- | --- | --- | --- | --- |
| C79 | Room templates with `extends` and merge rules; starter templates | New | 01 | New rooms and variants should be a few lines | User |
| C80 | Patterns (`grid`, `line`, `rows`, `along_wall`, `fill`) for repeated objects | New | 01 | Rooms are full of repeats (diffusers, desks, seats, crowds) | User |
| C81 | Components (desk cluster, check-in island, seat block, rack row) built on the equipment library | New | 01, 07 | Reuse groups; name real equipment, as commercial libraries do | User; [IND] |
| C82 | `vars` and safe arithmetic expressions (no `eval`) | New | 01 | Parametric rooms; shared files must not run code | User |
| C83 | Named scenarios and scenario matrices in the room file; **Run all scenarios** | New | 01, 09 | Test different scenarios from one file | User |
| C84 | Live 3D preview, estimate and positioned errors while editing YAML; `check`/`resolve`/`render` CLI; extra layout warnings | New | 01 | See a room before running it; catch mistakes early | User |
| C85 | 3D room editor on the page with comment-preserving YAML round trip | New | 01, 07 | Build rooms without typing YAML | User; [IND] |

Added for aircraft (user request; finding 9):

| # | Change | Type | Part | Finding | Source |
| --- | --- | --- | --- | --- | --- |
| C86 | `kind: cabin`: cross-section extruded along the fuselage; periodic seat-row section with cyclic ends | New | 14 | Labs simulate 4–10-row sections; flow balanced along the length | [ZhangZ09, You17, Lange22, NRC02] |
| C87 | Narrow-body and wide-body cabin templates (dimensions to confirm from makers' planning documents) | New | 14, 01 | No open cabin CAD exists | [Liu12a] |
| C88 | Slot diffusers as momentum-matched strip inlets aimed at crown or bins | New | 14 | 280 slots of 22 × 3 mm per diffuser can't be resolved | [Liu12a, Liu13] |
| C89 | Gaspers, floor-level returns, galley and lavatory extract | New | 14 | Cabin air system layout | [You17, NRC02] |
| C90 | Air properties from cabin pressure (≈ 0.89 kg/m³ at 75 kPa, 22 °C); supply as kg/min per passenger | Modified | 14 | Cabin altitude 2,440 m; CS-25 states outside air by mass | [NRC02, CS25] |
| C91 | Cabin turbulence: RNG default with an uncertainty note; transient or LES option | New | 14 | RNG fails in places in occupied cabins; LES best at 20×+ cost | [Liu13, You17, Liu12b] |
| C92 | CO₂ and age of air per seat | New | 14 | Ventilation is specified per person | [NRC02] |
| C93 | ASHRAE 161 cabin checks; in-flight PMV labelled "sea-level PMV" | New | 14 | 161 defers to 55 but adds cabin limits; PMV assumes sea-level pressure | [NASEM26, Pang14] |
| C94 | Lumped pull-down model and PCA sizing | New | 14 | Hot-day ground ops are the hardest case; A380 PCA example | [Zaparoli03, Aranjo12, NASEM26] |
| C95 | Gate CFD as steady snapshots along the pull-down; perfect-gas transient option | New | 14 | βΔT ≈ 0.09 strains Boussinesq | [Yin16] |
| C96 | Aircraft, jet bridge and holdroom as joined spaces in the terminal network | New | 08, 14 | No study of all three together; uses the door model | User |
| C97 | Cabin validation A1–A5 | New | 14 | Measured cabin data exists (digitise from figures) | [Liu12a, Liu13, ZhangZ09, Lange22, ZhangTJ20, Zaparoli03] |

Added for cars, buses and trains (user request; finding 10):

| # | Change | Type | Part | Finding | Source |
| --- | --- | --- | --- | --- | --- |
| C98 | `kind`: `bus`, `train_car` (extruded sections), `car` (box with cut body shapes); templates | New | 15 | Buses and trains are prismatic; cars aren't | [Khatoon17, Kaushik12] |
| C99 | Vehicle air systems: car face/foot/defrost vents; bus ceiling slot ducts; train roof units; fresh-air share | New | 15 | Published layouts and flows | [Zhou19, ZhangZ20bus, Schmeling22, Mommert26] |
| C100 | Solar ray cast through glazing onto surfaces and occupants (`simulation/solar.py`) | New | 15, 03 | Glazing is 50–75 % of car heat gain; sun on faces 259.5 W/m² | [Zhou19, NREL01] |
| C101 | Speed-dependent outside heat transfer; sun direction; parked/driving | New | 15 | External h rises with speed | [Fayazbakhsh13] *(to verify)* |
| C102 | Standing crowds 4–8 per m²; 85 W per seated passenger | New | 15 | Rail standard densities; train lab heat | [EN15663, Mommert26] |
| C103 | Door cycles at stops (20 s open / 120 s closed), route of stops, Singapore platform types | New | 15 | Buses and MRT open doors constantly | [Ravindra20, MOT24] |
| C104 | Air curtain at bus doors | New | 15 | AC power −20–28 % in a Singapore minibus | [BusCurtain20] |
| C105 | Pull-down model generalised to vehicles; steady soak then cool-down | Modified | 14, 15 | Long transient soaks are impractical | [SAE16, Hintea14] |
| C106 | Equivalent temperature per body segment; segmented occupants | New | 15 | PMV weak in non-uniform cabins; T_eq is the automotive standard | [Hintea14, Rolle22, ISO14505, SAEJ2234] |
| C107 | Vehicle comfort targets: 24.6 °C neutral (Singapore), MRT ~25 °C, EN 14750 / EN 13129 zones | New | 15 | Hot-climate and rail criteria | [Stuke14, MOT24, EN14750, EN13129] |
| C108 | Vehicle validation B1–B6 | New | 15 | Measured car, bus and train data exists | [Zhou19, Zhou20, ZhangZ20bus, Schmeling22, Mommert26, Woodward22, Ravindra20] |
| C109 | Radiation variant (`buoyantSimpleFoam` + `solarLoad` + `fvDOM`) kept as a later option | — | 15 | Commercial cabin CFD uses DO/S2S | [Vehicles review] |
| C110 | Vehicle surrogate from a set of steady runs | New | 09, 15 | 9 ms vs 30 min CFD with 200 runs | [ZhangT22] |

Added for a true 3D replay (user request):

| # | Change | Type | Part | Finding | Source |
| --- | --- | --- | --- | --- | --- |
| C111 | Every air cell recorded at every snapshot (full resolution up to 250 k cells; every n-th cell above, or Full 3D recording with level-of-detail streaming); final result always full | New | 17 | Today only slice cells are recorded, so the replay can't show the room's air in 3D | User |
| C112 | Compact binary volume files (float16, gzip) and a format version bump | New | 17, 11 | 60 full-resolution snapshots must stay streamable | User |
| C113 | Stacked slices layer in 3D | New | 17 | See several heights at once | User |
| C114 | Iso-surface layer (marching cubes in a Web Worker) with a value slider | New | 17 | Watch the cool zone form | User |
| C115 | Streamlines and animated particles seeded at diffusers, fans and open doors | New | 17 | See jets, throw and where air goes | User |
| C116 | Point cloud with range filter; clip plane; camera presets | New | 17 | Look inside the room | User |
| C117 | Video export of the playback; layers greyed for old runs; backfill of the final volume for old runs with `case/` | New | 17, 11 | Share replays; old runs keep working | User |
## Decisions

Decided on 2026-11-17: the user chose to follow every recommendation. **Chosen** is what the
parts assume.

| # | Question | Chosen | Alternative (not taken) |
| --- | --- | --- | --- |
| 1 | How to refine the mesh | Graded `blockMesh` (keeps structured indexing) | `snappyHexMesh` (true shapes; post-processing moves to OpenFOAM sampling) |
| 2 | Bladeless fan model | Body with intake/jet pair plus thrust | Actuator disc only |
| 3 | Default turbulence model | Decide from V2–V5; RNG with buoyancy production until then | Keep RNG without testing |
| 4 | Outdoor heat | Wall patches to outdoors | External air domain (more cells) |
| 5 | Air quality | CO₂, age of air, moisture as scalars | Thermal comfort only |
| 6 | Report format | Print view of the page | Server-side PDF library |
| 7 | Hardware for facility runs | Bigger instance started per run | Permanently larger instance |
| 8 | Getting big rooms in | DXF + device CSV, then editor; IFC later | IFC first |
| 9 | Whole terminal | All three levels | Whole-terminal CFD only |
| 10 | Cluster | AWS ParallelCluster, `hpc7g`, per run | National HPC (NSCC Singapore): cheaper, queued, off our account |
| 11 | Room file format | YAML + JSON Schema; JSON accepted on upload | JSON only |
| 12 | Openness | Publish solver settings and validation in every report | Keep the method internal |
| 13 | Radiation | Convective/radiant split, no radiation solve | `buoyantSimpleFoam` with `fvDOM` (slower, more accurate surfaces) |
| 14 | Singapore limits | Buy SS 553:2026 and SS 554:2026 and encode them | Use ASHRAE 55 only |
| 15 | Solar in vehicles | Ray-cast solar flux onto surfaces and occupants, Boussinesq solver kept | Radiation solver variant (`buoyantSimpleFoam` + `solarLoad` + `fvDOM`), later |

## Risks

- **Momentum sources diverged before.** Fans and diffusers ramp semi-implicit sources over a ring of
  cells; the fixed-velocity fan stays as a per-room fallback.
- **Wall heat-flux BCs in a Boussinesq solver** need `kappaMethod lookup`; spike on the sealed box
  first ([03](03-heat-and-envelope.md)).
- **Steady runs with openings converge poorly**; pseudo-transient fallback ([05](05-people-and-openings.md)).
- **More cells, longer runs**; offset by [12](12-performance.md).
- **Calibrating to one consultant figure** could fit an assumed input; record each calibrated value's
  basis, and rely on [10](10-validation.md).
- **Recalled values.** ISO 7726 angle-factor constants, the round-jet decay constant and ASHRAE
  heat splits were partly recalled by the reviews; each is marked *(to verify)* in its part.
- **Paywalled standards.** SS 553:2026, SS 554:2026, ISO 7730, ISO 7726 and ASHRAE 55 must be bought
  to confirm limits.

## References

Local files are under [references/](../../references/README.md). Where only an abstract was read,
the part says so.

### Sources the user gave

| Key | Reference | Local file |
| --- | --- | --- |
| MGX-W | Megagenix, "Hybrid Cooling CFD Simulation", https://megagenix.com.sg/cfd-consulting/hybrid-cooling-cfd-simulation/ | `megagenix-hybrid-cooling-cfd-simulation.pdf` |
| MGX-R | Megagenix, "Hybrid Cooling CFD Simulation" report (24 slides), https://megagenix.com.sg/wp-content/uploads/2025/01/HYBRID-COOLING-CFD-SIMULATION.pdf | `megagenix-hybrid-cooling-report.pdf` |
| BIAN25 | Bian Y., Schmidt O., Shi Y. (2025), "Operator learning for energy-efficient building ventilation control with CFD simulation of a real-world classroom", arXiv:2504.21243v2 | `arxiv-2504.21243v2.pdf` |
| TAK23 | Takken M., Wille R. (2024), "Accelerated CFD simulations of microfluidic devices by exploiting higher levels of abstraction", arXiv:2310.05557 | `arxiv-2310.05557.pdf` |
| BT | BroadTech Engineering, "HVAC Simulation", https://broadtechengineering.com/hvac-simulation/ | `broadtech-hvac-simulation.pdf` |
| MED | Rizqyandra R. (2026), "CFD Simulation of Airflow Distribution Inside HVAC Ducting", Medium, https://medium.com/@riqy.sci/cfd-simulation-of-airflow-distribution-inside-hvac-ducting-67ed91942aa4 | `medium-cfd-airflow-hvac-ducting.pdf` |
| NUS | Goh B. Y. F., "Utilizing HPC resources for HVAC CFD of train cabins", NUS IT, https://nusit.nus.edu.sg/technus/utilizing-hpc-resources-for-hvac-cfd-of-train-cabins/ | read, not kept |

### Solver, mesh and validation

| Key | Reference | Local file (`papers/numerics/`) |
| --- | --- | --- |
| Chen09 | Chen Q. (2009), "Ventilation performance prediction for buildings: a method overview and recent applications", Build. Environ. 44:848–858, doi:10.1016/j.buildenv.2008.05.025 | `chen-2009-ventilation-performance-prediction-overview.pdf` |
| Zhai07 | Zhai Z., Zhang Z., Zhang W., Chen Q. (2007), "Evaluation of various turbulence models in predicting airflow and turbulence in enclosed environments by CFD: Part 1", HVAC&R Res. 13(6):853–870, doi:10.1080/10789669.2007.10391459 | `zhai-2007-turbulence-models-enclosed-part1.pdf` |
| Zhang07 | Zhang Z., Zhang W., Zhai Z., Chen Q. (2007), "… Part 2: Comparison with experimental data from literature", HVAC&R Res. 13(6):871–886, doi:10.1080/10789669.2007.10391460 | `zhang-2007-turbulence-models-enclosed-part2.pdf` |
| ChenSrebric02 | Chen Q., Srebric J. (2002), "A procedure for verification, validation, and reporting of indoor environment CFD analyses", HVAC&R Res. 8(2):201–216, https://engineering.purdue.edu/~yanchen/paper/2002-6.pdf | `chen-2002-verification-validation-reporting-indoor-cfd.pdf` |
| Celik08 | Celik I. B., Ghia U., Roache P. J., Freitas C. J. (2008), "Procedure for estimation and reporting of uncertainty due to discretization in CFD applications", J. Fluids Eng. 130:078001, doi:10.1115/1.2960953 | `celik-2008-discretization-uncertainty-gci-asme-jfe.pdf` |
| SørensenNielsen03 | Sørensen D. N., Nielsen P. V. (2003), "Quality control of computational fluid dynamics in the indoor environment", Indoor Air 13(1):2–17 | — |
| Nielsen90 | Nielsen P. V. (1990), "Specification of a two-dimensional test case", IEA Annex 20, Aalborg University R9040 | `nielsen-1990-iea-annex20-2d-test-case.pdf` |
| Wang09 | Wang M., Chen Q. (2009), "Assessment of various turbulence models for transitional flows in an enclosed environment", HVAC&R Res. 15(6):1099–1119 | `wang-2009-turbulence-models-transitional-indoor.pdf` |
| Chen21 | Chen B., Liu S., Liu J., Jiang N., Chen Q. (2021), "A new wall function for indoor airflow with buoyancy effect", Build. Environ. 202:108029, doi:10.1016/j.buildenv.2021.108029 | `chen-2021-buoyancy-wall-function-indoor.pdf` |
| Chen98 | Chen Q., Yuan X. et al. (1998), displacement ventilation experimental data, Roomvent 98, https://www.aivc.org/sites/default/files/airbase_11494.pdf | `chen-1998-displacement-ventilation-experimental-data.pdf` |
| Blay92 | Blay D., Mergui S., Niculae C. (1992), mixed convection benchmark, ASME HTD-213:65–72 | — |
| vanHooff13 | van Hooff T., Blocken B., van Heijst G. J. F. (2013), "On the suitability of steady RANS CFD for forced mixing ventilation at transitional slot Reynolds numbers", Indoor Air 23:236–249, doi:10.1111/ina.12010 | — |
| Ramponi12 | Ramponi R., Blocken B. (2012), "CFD simulation of cross-ventilation for a generic isolated building", Build. Environ. 53:34–48, doi:10.1016/j.buildenv.2012.01.004 | — |
| Blocken15 | Blocken B. (2015), "Computational Fluid Dynamics for urban physics: … ten tips and tricks", Build. Environ. 91:219–245, doi:10.1016/j.buildenv.2015.02.015 | — |
| ASHRAE-RTS | ASHRAE, Principles of HVAC 9th ed. supplement, "Radiant Time Series Method", Table 1 radiant/convective fractions, https://xp20.ashrae.org/SupplementalFiles/PHVAC9/Radiant_Time_Series_(RTS)_Method.pdf | `ashrae-phvac9-supplement-rts-radiant-fractions.pdf` |
| Jiang-AIVC | Jiang, Chen & Moser, room heat sources (convective/radiative), https://www.aivc.org/sites/default/files/airbase_5630.pdf | — |
| OF-hotRoom | OpenFOAM `buoyantBoussinesqSimpleFoam` hotRoom tutorial, https://github.com/OpenFOAM/OpenFOAM-6/tree/master/tutorials/heatTransfer/buoyantBoussinesqSimpleFoam/hotRoom | — |
| OF-prgh | OpenFOAM `prghTotalPressure` / `prghPressure`, https://api.openfoam.com/2412/classFoam_1_1prghTotalPressureFvPatchScalarField.html | — |
| OF-bTS | OpenFOAM `fv::buoyancyTurbSource`, https://api.openfoam.com/2312/classFoam_1_1fv_1_1buoyancyTurbSource.html | — |

### Supply devices and fans

| Key | Reference | Local file (`papers/devices/`) |
| --- | --- | --- |
| SrebricChen02 | Srebric J., Chen Q. (2002), "Simplified numerical models for complex air supply diffusers", HVAC&R Res. 8(3):277–294, doi:10.1080/10789669.2002.10391442 | `srebric-2002-simplified-diffuser-models.pdf` |
| Nielsen92 | Nielsen P. V. (1992), "Description of supply openings in numerical models for room air distribution", ASHRAE Trans. AN-92-9-4, https://www.aivc.org/sites/default/files/airbase_5657.pdf | `nielsen-1992-supply-openings-numerical-models.pdf` |
| ChenMoser91 | Chen Q., Moser A. (1991), momentum method for diffusers (as described in [SrebricChen02]) | — |
| Zhang09 | Zhang T., Lee K., Chen Q. (2009), "A simplified approach to describe complex diffusers in displacement ventilation for CFD simulations", Indoor Air 19(3):255–267 | `zhang-2009-displacement-diffuser-simplified.pdf` |
| Huo00 | Huo Y. et al. (2000), "A systematic approach to describe the air terminal device in CFD simulation", Build. Environ. 35(6):563–576, doi:10.1016/S0360-1323(99)00047-5 *(abstract)* | — |
| ZhouHaghighat07 | Zhou L., Haghighat F. (2007), "Simplified method for modeling swirl diffusers", IAQVEC 2007, https://aivc.org/node/32588 *(abstract)* | — |
| Lee09 | Lee K. et al. (2009), UFAD diffuser modelling, https://engineering.purdue.edu/~yanchen/paper/2009-8.pdf | — |
| Gowreesunker13 | Gowreesunker B. L., Tassou S. A. (2013), airport terminal air distribution, BS2013, https://www.aivc.org/sites/default/files/p_999.pdf | — |
| Babich17 | Babich F. et al. (2017), "Transient three-dimensional CFD modelling of ceiling fans", Build. Environ. 123:37–49, doi:10.1016/j.buildenv.2017.06.039 | — |
| Babich22 | Babich F., Gupta R., Pasut W. (2022), "Transient 3D CFD modelling of ceiling fans: a comparison between detailed and simplified models", BSA 2022, https://pro.unibz.it/library/bupress/publications/fulltext/9788860461919_02.pdf | `babich-2022-ceiling-fan-detailed-vs-simplified.pdf` |
| Chen18 | Chen W. et al. (2018), "Experimental and numerical investigations of indoor air movement distribution with an office ceiling fan", Build. Environ. 130:14–26, doi:10.1016/j.buildenv.2017.12.016 | `chen-2018-office-ceiling-fan-exp-cfd.pdf` |
| Chen20 | Chen W. et al. (2020), "Ceiling-fan-integrated air conditioning: sidewall-supply jet interacting with a ceiling fan", Build. Environ. 171:106660, doi:10.1016/j.buildenv.2020.106660 | `chen-2020-ceiling-fan-integrated-sidewall-jet.pdf` |
| Liu18 | Liu S., Lipczynska A., Schiavon S., Arens E. (2018), "Detailed experimental investigation of air speed field induced by ceiling fans", Build. Environ. 142, doi:10.1016/j.buildenv.2018.06.037; data doi:10.6078/D1V67R | `liu-2018-ceiling-fan-airspeed-measurements.pdf` |
| Gao17 | Gao Y. et al. (2017), "Ceiling fan air speeds around desks and office partitions", Build. Environ. 124:412–440, doi:10.1016/j.buildenv.2017.08.029 | `gao-2017-ceiling-fan-desks-partitions.pdf` |
| Luo21 | Luo M. et al. (2021), "Detailed measured air speed distribution in four commercial buildings with ceiling fans", Build. Environ. 200:107979, doi:10.1016/j.buildenv.2021.107979 | `luo-2021-measured-airspeed-ceiling-fan-buildings.pdf` |
| Raftery20 | Raftery P., Douglass-Jaimes D. (2020), "Ceiling Fan Design Guide", CBE, https://escholarship.org/uc/item/6s44510d | `raftery-2020-ceiling-fan-design-guide.pdf` |
| Jafari16 | Jafari M. et al. (2016), "Numerical investigation of geometric parameter effects on the aerodynamic performance of a bladeless fan", Alexandria Eng. J. 55(1):223–233, doi:10.1016/j.aej.2015.11.001 *(abstract)* | — |
| Hussein94 | Hussein H. J., Capp S. P., George W. K. (1994), round jet, J. Fluid Mech. 258:31, doi:10.1017/S002211209400323X *(to verify)* | — |

### Comfort

| Key | Reference | Local file (`papers/comfort/`) |
| --- | --- | --- |
| ISO7730 | ISO 7730:2005, Ergonomics of the thermal environment: PMV, PPD and local thermal comfort (paywalled) | — |
| ISO7726 | ISO 7726:1998, Instruments for measuring physical quantities, Annex C angle factors (paywalled) | — |
| ASHRAE55 | ANSI/ASHRAE Standard 55-2023, Thermal environmental conditions for human occupancy (paywalled) | — |
| ASHRAE55-c | ASHRAE 55-2020 Addendum c (2021), https://www.ashrae.org/file%20library/technical%20resources/standards%20and%20guidelines/standards%20addenda/55_2020_c_20210430.pdf | — |
| ASHRAE113 | ASHRAE Standard 113, air diffusion performance index (paywalled) | — |
| PTC | pythermalcomfort 4.8.1 source, https://github.com/CenterForTheBuiltEnvironment/pythermalcomfort; Tartarini F., Schiavon S. (2020), SoftwareX 12:100578, doi:10.1016/j.softx.2020.100578 | — (download by hand) |
| Awbi92 | Awbi H., Croome D., Gan G. (1992), CFD of airflow and thermal comfort in offices, ISRACVE Tokyo | `awbi-1992-cfd-airflow-thermal-comfort-offices.pdf` |
| Arens15 | Arens E. et al. (2015), "Modeling the comfort effects of short-wave solar radiation indoors" (SolarCal), Build. Environ. 88:3–9 | `arens-2015-solarcal-shortwave-radiation-comfort.pdf` |
| Arens09 | Arens E. et al. (2009), "Moving air for comfort", ASHRAE Journal | `arens-2009-moving-air-for-comfort.pdf` |
| Lipczynska18 | Lipczynska A., Schiavon S., Graham L. T. (2018), ceiling fans in tropical offices, Build. Environ., doi:10.1016/j.buildenv.2018.03.013 | `lipczynska-2018-ceiling-fans-tropics-office.pdf` |
| Schiavon17 | Schiavon S. et al. (2017), air movement for tropically acclimatized people, Indoor Air 27:690, doi:10.1111/ina.12352 | `schiavon-2017-air-movement-tropically-acclimatized.pdf` |
| SS553 | Singapore Standard SS 553:2026, air-conditioning and mechanical ventilation in buildings (paywalled) | — |
| SS554 | Singapore Standard SS 554:2026, indoor air quality for air-conditioned buildings (paywalled) | — |

### People and openings

| Key | Reference | Local file (`papers/people-openings/`) |
| --- | --- | --- |
| Brohus96 | Brohus H., Nielsen P. V. (1996), "CFD models of persons evaluated by full-scale wind channel experiments", ROOMVENT'96, https://www.aivc.org/sites/default/files/airbase_11199.pdf | `brohus-nielsen-1996-cfd-models-of-persons-wind-channel.pdf` |
| GaoNiu05 | Gao N. P., Niu J. L. (2005), "CFD study of the thermal environment around a human body: a review", Indoor Built Environ. 14:5–16 *(abstract)* | — |
| Srebric07 | Srebric J. et al. (2007), manikin convective/radiative split *(abstract)* | — |
| Sankaran24 | Sankaran et al. (2024), plume of a real person vs manikin, Build. Environ. 252:111290, https://athene-forschung.rz.unibw-muenchen.de/doc/147899/147899.pdf *(abstract)* | — (download by hand) |
| Licina14 | Licina D. et al. (2014), human convective boundary layer, Build. Environ., doi:10.1016/j.buildenv.2014.01.016 *(abstract)* | — (download by hand) |
| Persily17 | Persily A., de Jonge L. (2017), "Carbon dioxide generation rates for building occupants", Indoor Air 27:868, doi:10.1111/ina.12383 | `persily-2017-co2-generation-rates-aivc.pdf` |
| Shih07 | Shih Y.-C. et al. (2007), moving person and door in an isolation room, Build. Environ., doi:10.1016/j.buildenv.2006.08.008 *(abstract)* | — |
| Saarinen15 | Saarinen P. E. et al. (2015), LES of door opening and human passage, PLoS ONE 10(7):e0130667, doi:10.1371/journal.pone.0130667 | `saarinen-2015-les-door-opening-human-passage.pdf` |
| Zheng23 | Zheng et al. (2023), door and walker with overset meshes, Build. Environ. 241:110486, doi:10.1016/j.buildenv.2023.110486 *(abstract)* | — |
| Tang13 | Tang J. W. et al. (2013), door-opening motions and air exchange, PLoS ONE 8:e66663, doi:10.1371/journal.pone.0066663 | `tang-2013-door-opening-motions-isolation.pdf` |
| Kalliomaki | Kalliomäki P. (2021), "Exchange airflows through doorways induced by door opening and occupant movement", doctoral dissertation 21/2021, Aalto University, https://aaltodoc.aalto.fi/items/a796d051-067e-4121-b2dd-a9694ede3196 | `kalliomaki-2021-exchange-airflows-doorways-thesis.pdf` |
| LaneSerff87 | Lane-Serff G. F., Linden P. F., Simpson J. E. (c. 1987), transient flow through doorways, AIVC #2650 | `lane-serff-1987-transient-flow-through-doorways.pdf` |
| Linden99 | Linden P. F. (1999), "The fluid mechanics of natural ventilation", Annu. Rev. Fluid Mech. 31:201–238, doi:10.1146/annurev.fluid.31.1.201 *(to verify)* | — |
| Steckler82 | Steckler K. D., Quintiere J. G., Rinkinen W. J. (1982), "Flow induced by fire in a compartment", NBSIR 82-2520 | `steckler-1982-flow-induced-by-fire-in-compartment.pdf` |
| KielWilson89 | Kiel D. E., Wilson D. J. (1989), door-swing pumping and density-driven flow, ASHRAE Trans. 95(2) | `kiel-wilson-1989-door-swing-pumping-density-driven-flow.pdf` |
| FrankLinden14 | Frank D., Linden P. F. (2014), air curtains, J. Fluid Mech. 756:130–164, doi:10.1017/jfm.2014.433 *(abstract)* | — |
| WangChen07 | Wang L., Chen Q. (2007), "Theoretical and numerical studies of coupling multizone and CFD models", Indoor Air 17:348–361, https://engineering.purdue.edu/~yanchen/paper/2007-2.pdf | `wang-chen-2007-coupling-multizone-cfd.pdf` |
| Wang10 | Wang L. (2010), CONTAM with embedded CFD0, HVAC&R Res., https://www.nist.gov/document/wang-2010-hvacrpdf *(abstract)* | — |
| Liu09 | Liu et al. (2009), Chengdu Shuangliu T1 indoor environment, IBPSA BS09:2138–2145 | `liu-2009-chengdu-airport-terminal-indoor-environment.pdf` |
| Hu24 | Hu et al. (2024), Xi'an Xianyang T3 radiant floor + displacement, Buildings 14:1355, doi:10.3390/buildings14051355 *(abstract)* | — (download by hand) |
| IATA-ADRM | IATA Airport Development Reference Manual, level-of-service space standards (via secondary summaries) | — |

### Industry

| Key | Reference | Local file (`papers/industry/`) |
| --- | --- | --- |
| IND | Industry review, 2026-11-17: Schneider EcoStruxure IT Design CFD (https://www.se.com/us/en/product-range/61858-ecostruxure-it-design-cfd/), Cadence Reality DC, Siemens FloEFD/FloVENT, Ansys Fluent/Discovery, SimScale, IES VE MicroFlo, DesignBuilder, Engys HELYX, NVIDIA PhysicsNeMo/Omniverse, Big Ass Fans SpecLab (https://column.construction.com/speclab-take-the-guesswork-out-of-comfort/, https://cfd.direct/cloud/aws/hpc-competency-2021/), Mitsubishi Electric, Halton/Price/TROX. Vendor speed and accuracy figures are marketing claims | `siemens-2019-floefd-hvac-module-factsheet.pdf`, `cadence-2025-reality-dc-datasheets.pdf`, `ansys-2017-discovery-live-realtime-gpu.pdf`, `dassault-2023-powerflow-cabin-comfort.pdf` |
| VanGilder | VanGilder J., real-time data-centre cooling analysis, Electronics Cooling (2011), https://www.electronics-cooling.com/2011/09/real-time-data-center-cooling-analysis/ | — |
| Kalibre20 | NTU Singapore (2020), surrogate-based calibration of data-centre CFD, arXiv:2001.10681 | `ntu-2020-kalibre-dc-cfd-calibration.pdf` |
| BCA-CFD | BCA Green Mark 2021 CFD guideline, https://www1.bca.gov.sg/docs/default-source/docs-corp-buildsg/sustainability/20210909_cfd-guideline_r1.pdf | — (download by hand) |

### Recent research (2022–2026)

| Key | Reference | Local file (`papers/recent/`) |
| --- | --- | --- |
| Kent23 | Kent M., Huynh N. K., Mishra A. K., Tartarini F., Lipczyńska A., Li J., … Schiavon S. (2023), "Energy savings and thermal comfort in a zero energy office building with fans in Singapore", Build. Environ. 243:110674, doi:10.1016/j.buildenv.2023.110674 *(abstract)* | — (download by hand) |
| Tartarini26 | Tartarini F., Chong A., Cheung T., Jay O., Kent M., Li J., … (2026), "Ten questions concerning air movement as a primary cooling strategy: fan-first cooling", Build. Environ. 115218, doi:10.1016/j.buildenv.2026.115218 *(abstract)* | — (download by hand) |
| ZhangN23 | Zhang, Kircher, Cai, … Norford (2023), "Mitigating peak load and heat stress under heatwaves by optimizing fan speed and thermostat setpoint", J. Build. Perf. Sim., doi:10.1080/19401493.2023.2180538 *(abstract)* | — |
| Buckle26 | Buckle, Zhang, Liu, Liang, Shi, Lei (2026), "Mapping airflow interactions in a ceiling fan array", dataset, doi:10.6084/m9.figshare.32354610 *(abstract)* | — (download by hand) |
| Lei23 | Lei, Peng, Chong, Ooka (2023), "IEQ assessment of mixed-mode ventilation with ceiling fans in the tropics", E3S Web Conf. 396:01086, doi:10.1051/e3sconf/202339601086 *(abstract)* | — |
| Yang23 | Yang, Wang, Raftery, … Wargocki (2023), "Comparing airborne infectious aerosol exposures in sparsely occupied large spaces utilizing large-diameter ceiling fans", Build. Environ. 231:110022, doi:10.1016/j.buildenv.2023.110022 *(abstract)* | — |
| Guo23 | Guo, Wan, Chen, … (2023), radiant ceiling with a ceiling fan, Energy Build. 113492, doi:10.1016/j.enbuild.2023.113492 *(abstract)* | — |
| Solmaz26 | Solmaz et al. (2026), "Room surface convective heat transfer with ceiling fans and its effect on radiant cooling systems", J. Build. Perf. Sim., doi:10.1080/19401493.2026.2656928 *(abstract)* | — |
| FanTransient26 | (2026), "Validated transient CFD study of ceiling fan-induced airflow", J. Build. Perf. Sim., doi:10.1080/19401493.2026.2678829 *(search snippet only)* | — |
| Babich22 | See Devices (same paper; a second copy from Zenodo, doi:10.13124/9788860461919_02, is in `papers/recent/`) | `babich-2022-ceiling-fan-detailed-vs-implicit-cfd.pdf` |
| ChenGorle22 | Chen C., Gorlé C. (2022), "Full-scale validation of CFD simulations of buoyancy-driven ventilation in a three-story office building", arXiv:2203.05670 | `arxiv-2203.05670-chen-gorle-2022-fullscale-validation-buoyancy-ventilation.pdf` |
| Singh25 | Singh, Biswal, Naik, Bose, Sinha (2025), "Assessment of RANS simulation for hybrid ventilation in a reduced-scale classroom model", arXiv:2512.22300 | `arxiv-2512.22300-singh-2025-rans-door-jet-hybrid-ventilation.pdf` |
| Sudirman24 | Sudirman, van Hooff, Gillmeier, … (2024), "Validation study of cross-ventilation in a realistic building geometry: RANS, SAS and LES", Build. Environ. 112354, doi:10.1016/j.buildenv.2024.112354 *(title only)* | — |
| Leuenberger24 | Leuenberger, Yang, Münzel, Verzicco, Lohse, Bourouiba (2024), "Fast monotonically integrated LES solver for indoor ventilation", Flow, doi:10.1017/flo.2024.11 | `leuenberger-2024-miles-les-indoor-ventilation.pdf` |
| Hajdukiewicz24 | Hajdukiewicz, González Gallero, Mannion, Loomans, Keane (2024), "A narrative review to credible CFD models of naturally ventilated built environments", Renew. Sust. Energy Rev. 198:114404, doi:10.1016/j.rser.2024.114404 *(abstract)* | — |
| Zasimova23 | Zasimova, Podmarkova, Ivanov, Marinova (2023), "Evaluation of CFD-predicted thermal comfort uncertainties based on a seated thermal manikin test case", IOP EES 1185:012041 | `zasimova-2023-cfd-thermal-comfort-uncertainty-manikin.pdf` |
| HwangGorle22 | Hwang, Gorlé (2022), "LES of wind-driven cross ventilation, Part 1", arXiv:2204.00786 | `arxiv-2204.00786-hwang-gorle-2022-les-cross-ventilation-validation.pdf` |
| PTC-CL | pythermalcomfort CHANGELOG, v3.0 to v4.8.1, https://github.com/CenterForTheBuiltEnvironment/pythermalcomfort | — |
| Ficker26 | Ficker (2026), "Ab initio computations of the mean radiant temperature of indoor spaces", Case Stud. Therm. Eng. 107731, doi:10.1016/j.csite.2026.107731 *(title only)* | — |
| Fatahian26 | Fatahian et al. (2026), "Pathway-specific CFD investigation of ventilation, thermal stratification, and local discomfort in a full-scale smart house", Build. Environ. 115304 *(abstract)* | — |
| Soultanzadeh25 | Babadi Soultanzadeh, Wang, Ouf (2025), "Occupant-centric demand-controlled ventilation strategy for airport terminals using Wi-Fi data and CFD simulations", Build. Environ. 289:114073, doi:10.1016/j.buildenv.2025.114073 *(abstract)* | — (download by hand) |
| Yan24 | Yan, Yu, Cui, Ma, Zhu, Cai (2024), airport terminal winter thermal environment, Energy Built Env., doi:10.1016/j.enbenv.2024.10.001 *(abstract)* | — (download by hand) |
| Zhao22 | Zhao, Feng, Ma (2022), "Numerical evaluation on IEQ during high numbers of occupied passengers in the departure hall of an airport terminal", J. Build. Eng. 51:104276 *(title)* | — (download by hand) |
| Chahardoli25 | Chahardoli, Nikoopayan Tak, Lesan, Mousavi, Bhattacharya (2025), "Analysis of the effects of a swing door opening on indoor airflow fields", Buildings 16(1):54, doi:10.3390/buildings16010054 *(abstract)* | — (download by hand) |
| Mateus24 | Mateus, Pinto, Pereira (2024), "CFD methodology for predicting thermal plume from heat source", Build. Environ. 257:111526, doi:10.1016/j.buildenv.2024.111526 *(abstract)* | — |
| GaoQ24 | Gao, Qian, Dong, Liu (2024), "Rapid prediction of indoor airflow field using operator neural network with small dataset", Build. Environ. 251:111175, doi:10.1016/j.buildenv.2024.111175 *(abstract)* | — |
| Ding25 | Ding, Zhang, Zhang, Zhang, Xuan (2025), "A Fourier neural operator-based method for rapid prediction of 3D indoor airflow dynamics", Building Simulation 18, doi:10.1007/s12273-025-1263-5 *(abstract)* | — |
| Sarkar25 | Sarkar, Guillen-Perez, … (2025), "Fast 3D Surrogate Modeling for Data Center Thermal Management", arXiv:2511.11722 | `arxiv-2511.11722-sarkar-2025-3d-voxel-surrogate-data-center.pdf` |
| WangS25 | Wang S., Thuerey N., Geyer P. (2025), "Component-based ML for indoor flow and temperature fields", arXiv:2507.19233; Wang & Geyer (2026), arXiv:2610.15885 | `arxiv-2507.19233-wang-2025-component-based-ml-indoor-flow.pdf`, `arxiv-2610.15885-wang-geyer-2026-geometry-conditioned-nn-indoor.pdf` |
| Lee26 | Lee, Faulkner, Zuo (2026), "An impulse-based fluid dynamics for fast indoor airflow simulation", SimBuild 2026, doi:10.26868/30680611.2026.1294 *(abstract)* | — (download by hand) |
| Korhonen22 | Korhonen et al. (2022/2024), GPU LES on Cartesian immersed-boundary grids vs OpenFOAM, arXiv:2204.02107; J. Comput. Sci., doi:10.1016/j.jocs.2024.102265 | `arxiv-2204.02107-korhonen-2022-gpu-les-indoor-airflow.pdf` |
| Jung26 | Jung et al. (2026), "Drifting models for surrogate flow modeling", arXiv:2606.07481 | `arxiv-2606.07481-jung-2026-drifting-models-flow-surrogate.pdf` |
| WeiOoka23 | Wei, Ooka (2023), indoor airflow field reconstruction using PINN, Build. Environ., doi:10.1016/j.buildenv.2023.110563 *(title)* | — |
| YangBES25 | Yang, Yoon, Yoo (2025), "Optimization of the boundary condition treatment for coupled BES–CFD simulation", Build. Environ., doi:10.1016/j.buildenv.2025.113799 *(title)* | — |
| Piscaglia23 | Piscaglia, Ghioldi (2023), "GPU acceleration of CFD simulations in OpenFOAM", Aerospace 10:792 *(title)* | — |
| BEAR-CFD | BEAR-CFD dataset, https://huggingface.co/datasets/alwaysbyx/Bear-CFD-dataset; code https://github.com/alwaysbyx/BuildingControlCFD | — |

### Aircraft

| Key | Reference | Local file (`papers/aircraft/`) |
| --- | --- | --- |
| Liu12a | Liu W. et al. (2012), "Accurate and high-resolution boundary conditions and flow fields in the first-class cabin of an MD-82 commercial airliner", Atmos. Environ. 56:33–44, https://engineering.purdue.edu/~yanchen/paper/2012-6.pdf | `liu-2012-md82-first-class-boundary-conditions.pdf` |
| Liu12b | Liu W. et al. (2012), "State-of-the-art methods for studying air distributions in commercial airliner cabins", Build. Environ. 47:5–12, https://engineering.purdue.edu/~yanchen/paper/2012-1.pdf | `liu-2012-state-of-the-art-cabin-air-distribution.pdf` |
| Liu13 | Liu W., Wen J., Lin C.-H., Liu J., Long Z., Chen Q. (2013), "Evaluation of various categories of turbulence models for predicting air distribution in an airliner cabin", Build. Environ. 65:118–131, https://engineering.purdue.edu/~yanchen/paper/2013-4.pdf | `liu-2013-turbulence-models-airliner-cabin.pdf` |
| ZhangZ09 | Zhang Z. et al. (2009), "Experimental and numerical investigation of airflow and contaminant transport in an airliner cabin mockup", Build. Environ. 44(1):85–94, https://engineering.purdue.edu/~yanchen/paper/2009-1.pdf | `zhang-2009-airliner-cabin-mockup-contaminant.pdf` |
| You17 | You R. et al. (2017), "Investigating the impact of gaspers on cabin air quality in commercial airliners with a hybrid turbulence model", Build. Environ. 111:110–122, doi:10.1016/j.buildenv.2016.10.018 | `you-2017-gaspers-hybrid-turbulence-model.pdf` |
| ChenW17 | Chen W. et al. (2017), "Ventilation similarity of an aircraft cabin mockup with a real MD-82 commercial airliner", Build. Environ. 111:80–90 | `chen-2017-mockup-vs-md82-ventilation-similarity.pdf` |
| Yin16 | Yin H. et al. (2016), "Modeling dynamic responses of aircraft environmental control systems by coupling with cabin thermal environment simulations", Build. Simul. 9(4):459–468 | `yin-2016-ecs-cabin-coupled-ground-dynamics.pdf` |
| Zaparoli03 | Zaparoli E. L., de Andrade C. R. (2003), "Simulation of the aircraft cabin cool-down and warm-up processes", COBEM 2003, https://abcm.org.br/anais/cobem/2003/html/pdf/COB03-0810.pdf | `zaparoli-2003-cabin-cool-down-warm-up.pdf` |
| Aranjo12 | Aranjo, Hughes, Chaudhry (2012), "Performance investigation of ground cooling for the Airbus A380 in the United Arab Emirates", Appl. Therm. Eng. 36:87–95, doi:10.1016/j.applthermaleng.2011.12.002 | `aranjo-2012-a380-ground-cooling-uae.pdf` |
| Lange22 | Lange P. et al. (2022), "Comparison of two ceiling-based ventilation strategies for twin-aisle aircraft cabins", Indoor Air, https://elib.dlr.de/145912/ | `lange-2022-dlr-twin-aisle-ceiling-ventilation.pdf` |
| ZhangTJ20 | Zhang et al. (2020), PIV and POD of large-scale circulation in a B737 cabin mockup, Build. Environ., doi:10.1016/j.buildenv.2020.107224 *(abstract)* | — |
| NRC02 | National Research Council (2002), "The Airliner Cabin Environment and the Health of Passengers and Crew", https://www.nationalacademies.org/read/10238/chapter/4 *(summary pages)* | — |
| NASEM26 | National Academies (2026), "Health and Safety Impacts of Aircraft Cabin Temperatures", doi:10.17226/29472, https://www.nationalacademies.org/read/29472/chapter/4 (source for ASHRAE 161-2023 limits) *(summary pages)* | — |
| CS25 | EASA CS-25.831 Ventilation, https://www.easa.europa.eu/en/document-library/easy-access-rules/online-publications/easy-access-rules-large-aeroplanes-cs-25 | — |
| Pang14 | Pang et al. (2014), cabin comfort in 31 flights, corrected PMV and adaptive model, Chin. J. Aeronaut. *(abstract)* | — |
| Talaat21 | Talaat K. et al. (2021), "Simulation of aerosol transmission on a Boeing 737 airplane with intervention measures for COVID-19 mitigation", Phys. Fluids, doi:10.1063/5.0044720 *(abstract)* | — |
| Raposo22 | Raposo, Sousa (2022), RANS study of a 767 cabin mockup, ICAS 2022, https://www.icas.org/ICAS_ARCHIVE/ICAS2022/data/papers/ICAS2022_0911_paper.pdf | — |
| Schmeling23 | Schmeling D., Shishkin A., Schiepel D., Wagner C. (2023), "Numerical and experimental study of aerosol dispersion in the Do728 aircraft cabin", CEAS Aeronaut. J. 14:509–526 *(abstract)* | — |
| ASHRAE161 | ANSI/ASHRAE Standard 161-2023, Air quality within commercial aircraft (paywalled; values via [NASEM26]) | — |
| SAE-ARP6986 | SAE ARP6986, PCA through boarding bridges (paywalled) | — |

### Cars, buses and trains

| Key | Reference | Local file (`papers/vehicles/`) |
| --- | --- | --- |
| Zhou19 | Zhou et al. (2019), thermal comfort of a car while driving (Purdue/Tianjin), Build. Environ. 149:109 | `zhou-2019-thermal-comfort-car-driving.pdf` |
| Zhou20 | Zhou et al. (2020), driver thermal sensation under solar radiation | `zhou-2020-driver-thermal-sensation-solar.pdf` |
| Hintea14 | Hintea et al. (2014), comparison of comfort models in a car cabin | `hintea-2014-comfort-models-car-cabin.pdf` |
| Rolle22 | Rolle (2022), objective thermal comfort in cars, TUM dissertation | `rolle-2022-objective-thermal-comfort-car.pdf` |
| Stuke14 | Stuke, Bengler (2014), EVA interior cooling, TUM CREATE Singapore | `stuke-2014-eva-interior-cooling-singapore.pdf` |
| ZhangZ20bus | Zhang Z. et al. (2020), aerosols in an urban bus, arXiv:2010.06690 | `zhang-2020-aerosols-urban-bus.pdf` |
| Ravindra20 | Ravindra (2020), unsteady interior climate of electric buses, Chalmers thesis | `ravindra-2020-unsteady-interior-climate-electric-buses.pdf` |
| Schmeling22 | Schmeling D. et al. (2022), aerosol in an ICE train carriage, Build. Environ. 222:109363 | `schmeling-2022-aerosol-ice-train-carriage.pdf` |
| Mommert26 | Mommert et al. (2026), aerosol and ventilation in passenger trains, DLR | `mommert-2026-aerosol-ventilation-passenger-trains.pdf` |
| ZhangT22 | Zhang T. et al. (2022), ML surrogates of CFD for car cabin temperature (Siemens), arXiv:2205.08355 | `zhang-2022-ml-surrogates-cfd-cabin.pdf` |
| Khatoon17 | Khatoon S., Kim M.-H. (2017), car cabin CFD, Energies 10:1710, doi:10.3390/en10111710 *(abstract)* | — (download by hand) |
| Kaushik12 | Kaushik S., Han T., Chen K.-H. (2012), virtual thermal manikin, SAE 2012-01-0315 *(abstract; paywalled)* | — |
| Vanos18 | Vanos J. et al. (2018), parked-vehicle hot soak, Temperature, doi:10.1080/23328940.2018.1468205 *(abstract)* | — |
| NREL01 | NREL/PPG (2001), solar-reflective glazing, SAE 2001-01-3077 *(abstract)* | — (download by hand) |
| Fayazbakhsh13 | Fayazbakhsh M., Bahrami M. (2013), vehicle cabin heat load, SAE 2013-01-1507 *(abstract)* | — |
| SAE16 | SAE 2016-01-0213, steady soak then transient cool-down *(abstract)* | — |
| Woodward22 | Woodward H. et al. (2022), intercity train carriage CO₂, aerosol and CFD, Indoor Air (PMC9827851) | — (download by hand) |
| Woodward21 | Woodward H. et al. (2021), train carriage airflow experiments, Atmosphere 12:1267 | — (download by hand) |
| BusCurtain20 | (2020), air curtain on a Singapore minibus, Int. J. Automot. Technol., doi:10.1007/s12239-020-0015-x *(abstract)* | — (download by hand) |
| MOT24 | Ministry of Transport Singapore, parliamentary reply on MRT temperatures (Oct 2024) *(web)* | — |
| EN15663 | EN 15663, rail vehicle reference masses (standing densities, via a secondary source) | — |
| ISO14505 | ISO 14505 parts 1–4, ergonomics of the thermal environment in vehicles (paywalled) | — |
| SAEJ2234 | SAE J2234, equivalent temperature (paywalled) | — |
| EN14750 | EN 14750:2024, air conditioning for urban and suburban rolling stock (paywalled) | — |
| EN13129 | EN 13129:2016, air conditioning for main-line rolling stock (paywalled) | — |
| Farrington | Farrington et al. (NREL), glazing share of cabin heat gain *(cited in search results; to verify)* | — |
| Vehicles review | Literature review for part 15, 2026-11-17 (this plan's research) | — |
