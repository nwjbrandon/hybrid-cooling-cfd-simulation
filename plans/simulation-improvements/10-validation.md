# 10. Validation

Today every run checks its own energy balance, and the office is compared with one consultant
study whose inputs are partly assumed. That shows the code is consistent, not that it is right.
Chen & Srebric, and Sørensen & Nielsen, make validation against measured data a minimum reporting
requirement for indoor CFD [ChenSrebric02, SørensenNielsen03]; commercial tools that are trusted
publish their validation (VanGilder's papers, the FloVENT SmartPart basis) [IND].

**Why this changes:** C56 to C58, C69, C71 and C76 in the [README](README.md#changes-and-the-findings-behind-them).

## Benchmarks

`validation/<case>/` holds a room YAML, the measured data (CSV), and a script that runs the case
and plots CFD against measurement. Results go in `how-it-works.md` and the report's method
section, and are regenerated when the solver set-up changes.

| # | Case | Geometry | Tests | Data | Source |
| --- | --- | --- | --- | --- | --- |
| V1 | Sealed box (exists) | 2 × 2 × 2.5 m, 500 W | Energy conservation | Analytic | — |
| V2 | IEA Annex 20 2D | 9 × 3 m, slot h = 0.168 m, Re 5,000, isothermal | Wall jet, recirculation | LDA profiles (XLS from Aalborg) | [Nielsen90] |
| V3 | Blay mixed convection | 1.04 × 1.04 × 0.7 m, heated floor, cold slot | Buoyancy + forced flow | Profiles in [Zhang07] | [Blay92, Zhang07] |
| V4 | Wang & Chen room | 2.44 m cube, slot inlet; empty, box, heated box (700 W) | Plume in mixed convection | In the paper | [Wang09] |
| V5 | MIT displacement offices | Small office, partitioned office, classroom with people, PCs, lights | Real heat sources; closest to our rooms | 54 points: velocity, T, tracer, wall T | [Chen98] |
| V6 | Ceiling fan chamber | 1.52 m fan, 5.5 m chamber; single and double fan | Fan model ([04](04-devices.md)) | ~20,000 points, Dryad doi:10.6078/D1V67R | [Liu18, Gao17] |
| V7 | Sidewall jet with ceiling fan | Hybrid case | Diffuser + fan interaction | In the paper | [Chen20] |
| V8 | Doorway exchange | Room-corridor door, 55 tests | Openings ([05](05-people-and-openings.md)) | Velocity and T profiles, neutral plane | [Steckler82] |
| V9 | Person plume | Heated person / manikin | People ([05](05-people-and-openings.md)) | PIV profiles | [Sankaran24, Licina14, Brohus96] |
| V10 | Airport terminal | Chengdu T1 | Large space | Measured T, survey | [Liu09] |
| V11 | Singapore ceiling fan array | Six 1.32 m fans in an office, 14 configurations | Multi-fan model at our grid scale (C69) | 24,038 averaged hot-wire records at 0.1/0.6/1.1/1.7 m, 3D room model | [Buckle26] |
| V12 | Buoyancy-driven office building | Three-storey atrium office, full scale | Boundary-condition uncertainty | Measured floor temperatures | [ChenGorle22] |

**Uncertainty bands** (C71). A single run hides how much the answer depends on uncertain inputs.
Boundary conditions dominate: floor-averaged temperature came within 0.3 °C only once surface
temperatures were right [ChenGorle22], and most published indoor CFD reports no grid check while a
third validate only qualitatively [Hajdukiewicz24]. For validation cases and, on request, any run:
sample the uncertain inputs (wall and slab surface temperatures ±1 K, diffuser flows ±10–30 %
[Soultanzadeh25], heat gains ±10 %) in 8–16 runs and show the spread on the maps and in the report.

**GPU LES verification tier** (C76, to evaluate). For a critical zone, an LES on one GPU is now
feasible: a 580 m³ lecture hall at 7.1 M cells in under 24 h [Leuenberger24]; a GPU LES ran 3–4×
faster than OpenFOAM [Korhonen22]. Evaluate as a way to check a RANS result locally, not as a
default.

For each case, report the error at the measurement lines for RNG k-ε (with buoyancy production) and
realizable k-ε. That decides the default turbulence model (decision 3).

## Acceptance

| Check | Accept |
| --- | --- |
| V1 | Exhaust within 1 % of analytic on every preset and the graded grid |
| V2–V5 | Normalised mean error at the lines no worse than published RANS results in [Zhang07, Wang09] for the same model |
| V6 | Speed at 1.1 m within 20 % at 80 % of points after thrust calibration |
| V8 | Neutral plane within 0.2 H; exchange within 20 % |
| V7 | Speed and T at the measured lines within the errors the paper reports for its own CFD |
| V9 | Plume volume flux 1.5 m above the head within 25 % of [Sankaran24]; peak boundary-layer speed 0.15–0.25 m/s [Licina14] |
| V10 | Occupied-zone mean T within 1 K of the measured mean |
| V11 | Speed at 1.1 m within 25 % at 75 % of grid points for each of the 14 configurations after one thrust calibration per speed step |
| V12 | Floor-averaged T within 0.5 K (the paper reached 0.3 K with the right surface temperatures) |
| A2–A4, B1–B6 | In [14](14-aircraft.md) and [15](15-vehicles.md); where a part gives none: T within 1 K at 80 % of points, speed within 30 % |
| Office vs consultant | Occupied zone below 26 °C; peak at 1.2 m 0.7–1.5 m/s; lowest plain ISO PMV at 1.2 m −1.4 to −0.6 **among cells with speed ≤ 1 m/s** (cells above are out of the model's range after C33; kept from the first plan) |
| Every library room | Energy within 1 %, mass within 0.1 % ([02](02-mesh-and-solver.md)) |
| Office GCI | < 5 % on mean occupied T and PMV share ([02](02-mesh-and-solver.md)) |

## Tests

V1 stays the fast OpenFOAM smoke test. V2 onwards are marked `validation`: PR 7 adds the marker to
`pyproject.toml` and excludes it by default (`addopts = "-m 'not openfoam and not validation'"`).
They run by hand in the container (there is no CI or nightly job) and write plots to
`validation/results/`.
