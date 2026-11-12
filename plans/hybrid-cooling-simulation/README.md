# Hybrid cooling simulation demo

A standalone demo in `resources/simulation/`. You describe a room's cooling setup: supply air,
ceiling fans, people and lights. The demo shows temperature, air speed and comfort (PMV) across the
room. It gives an instant estimate, and a full CFD run in minutes (coarse mesh) or under an hour
(fine mesh).

It runs locally with `docker compose up` or on one EC2 instance. Its README holds the setup and
deploy steps. It reproduces the study Megagenix sells as a "hybrid cooling CFD simulation", so
stakeholders can see what an in-house version would look like before anything goes into the main
app.

Three problems it answers for the demo:

1. **Cooling design questions go to consultants.** Each "can we cut supply air?" or "do the fans
   keep the room under 26°C?" is a separate study, done outside the twin with its own CAD model.
2. **Nobody has seen it run in-house.** There is no physics code in the repo to point at. A demo
   shows the method, the run time and the cost on our own AWS account.
3. **The main app's compute doesn't fit CFD.** Lambdas stop at 15 minutes and 4 GB, and the ECS
   services get at most 1 vCPU and 2 GB. So the demo stays out of the main app and runs on its own
   machine.

## Scope

Everything lives in `resources/simulation/`. Nothing else in the repo changes except two index
pages.

- `simulation/` (Python package): room scene model, energy balance and comfort maths
  ([01](01-comfort-model.md)).
- `simulation/case/`: writes the OpenFOAM case, meshes, solves and post-processes the slices
  ([02](02-solver.md)).
- `main.py` and `index.html`: a FastAPI app that runs the estimate and the CFD runs, and serves a
  single web page with the scenario form and the slice viewer ([03](03-web-app.md)).
- `Dockerfile`, `docker-compose.yml`, `deploy/` (Terraform for one EC2 instance) and `README.md`
  (setup, run, deploy, tear down) ([04](04-deploy.md)).
- `scenes/`: the reference room and three what-if scenes, checked against the report
  ([05](05-validation.md)).
- `resources/README.md` and `docs/project-readmes.md`: a row for the new tool.

Not in scope:

- **Anything in the main app:** tables, backend routes, `infra/`, console tab or permissions. The
  demo doesn't import `packages/` or call any service. If it is adopted, a new plan moves the
  comfort maths into `packages/` and the runs onto Fargate.
- **Liquid or data-centre cooling:** racks, CRAH units or CDUs. The reference study is air-side
  only.
- **Transient runs, radiation models and calibration against real sensors.**
- **Public access.** The EC2 instance has no open ports. You reach it through an SSM port forward.

## Findings

Read on 2026-11-12 from the Megagenix page and its linked PDF report (24 slides), and checked
against `main` at `bbe0f4ce5`.

### 1. How the reference simulation works

The study models one office room ("Level 6 Room 1"). It is cooled by a supply air diffuser and four
bladeless fans. The goals are to keep the room below 26°C and PMV between −1 and +1. "Hybrid" means
two air-side devices working together: the diffuser removes the heat, and the fans move air across
people so they feel cooler. There is no liquid cooling.

The method is standard steady-state RANS CFD in five steps:

1. **Geometry.** A 3D CAD model built from the layout and site measurements. It includes the room,
   working tables, people, lights, the fans and the supply diffuser. An external domain encloses
   the room so heat from the 33°C outdoors reaches it through the walls.
2. **Mesh.** The air volume is split into 1.3 million cells.
3. **Boundary conditions.** These come from the client's input table:

   | Item | Value | How CFD represents it |
   | --- | --- | --- |
   | Supply air | 2,780 m³/h at 15°C | Velocity inlet at the diffuser face |
   | Bladeless fans | 4 units | Momentum source or inlet/outlet pair that pushes air without adding it |
   | People | 24 | Heat-emitting body surfaces |
   | 23 W linear lights | 670 W total | Heat flux on the light surfaces |
   | 16 W and 19 W LED downlights, emergency lights | 6, 3 and 2 units | Heat flux |
   | Outdoor air | 33°C max | Temperature on the external domain |
   | Return or exhaust | not stated | Pressure outlet |

4. **Solve.** The model treats the flow as 3D, steady, incompressible and turbulent. It solves
   continuity, momentum and energy in every cell, plus the turbulence-model equations, until the
   residuals stop changing. Buoyancy (warm air rising) comes through the energy equation. The
   report doesn't name the turbulence model, the software or the radiation treatment.
5. **Post-process.** It cuts horizontal planes at 0.6 m (ankle and seat), 1.2 m (seated head),
   1.8 m (standing head) and 2.5 m (fan level). On each plane it plots temperature, air speed and
   PMV. PMV is Fanger's comfort index, computed per cell from the local air temperature, radiant
   temperature, air speed and humidity, plus assumed activity and clothing.

Results: the room stays below 26°C. Air speed in the occupied zone stays below 1.5 m/s (1.08 m/s
peak at 1.2 m) and reaches up to 5 m/s under the fans. PMV stays within ±1, but the lowest value
is −0.99 at 1.2 m, so people are close to "slightly cool". The report recommends reducing supply
air to save energy.

### 2. A hand energy balance predicts the result

The supply air removes about 950 W per kelvin of temperature rise
(0.772 m³/s × 1.2 kg/m³ × 1,006 J/kg·K). The internal sensible load is about 2.8 kW:

- 24 people at about 75 W each (ASHRAE seated office): 1.8 kW.
- Lights: 0.82 kW from the input table.
- Fans: about 0.16 kW, assumed, since the table gives no power.

Without the envelope, that raises the air only about 3 K, from 15°C to about 18°C. To push the
exhaust up to 26°C would take about 10.5 kW. The diffuser is oversized for the internal load,
which is why PMV sits near −1. A zone energy balance gives the same headline answer in
milliseconds, so it becomes the instant estimate (decision 7).

### 3. Gaps in the reference method

- **PMV at high air speed.** ISO 7730 and ASHRAE 55 limit plain PMV to still air, about 0.1 to
  0.2 m/s. Above that, ASHRAE 55 uses the SET-based cooling effect. The report applies PMV at up
  to 1.08 m/s without saying it adjusted for this.
- **Missing inputs.** The report gives no room dimensions, wall or glazing U-values, solar gain,
  relative humidity, metabolic rate or clothing value. The demo has to assume them (see 05), so it
  can only match the report's numbers approximately.
- **One scenario only.** There is no fan-off, peak-occupancy or reduced-supply case, even though
  the recommendation depends on one. The demo ships these as what-if scenes.

### 4. Where the demo sits

- **No physics or CFD code in the repo**, so the demo has nothing to reuse and nothing to keep in
  sync.
- **The `resources/` tools are self-contained.** `kinesis/` and `pubsub/` each have their own
  `pyproject.toml`, `uv.lock`, `ruff.toml` (320-character lines), `lint.sh`, `.env.example`,
  Dockerfile, docker-compose and README. `kinesis/` also serves a plain `index.html`. CI doesn't
  build, lint or test them. The demo follows the same shape.
- **The compute limits** (Lambda 4,096 MB / 900 s; ECS 1 vCPU / 2 GB) are why the demo runs on one
  EC2 instance, not in the app's stack.

## Decisions

Updated on 2026-11-12 after building: rows 5, 6, 9, 10 and 11 changed during the build, and row 13
is new. **Chosen** is what the code does now.

| # | Decision | Chosen | Alternative |
| --- | --- | --- | --- |
| 1 | Where it lives | `resources/simulation/`, standalone, no imports from `packages/` or the services | Build it into the main app now (schema, routes, Fargate, console tab) |
| 2 | CFD solver | OpenFOAM v2512 (`buoyantBoussinesqSimpleFoam`), arm64 and x86-64 images | Ansys Fluent or SimScale (per-core licences) |
| 3 | Processes | One image: FastAPI app + OpenFOAM, runs as subprocesses, one at a time | Separate API and solver containers with a queue |
| 4 | Run storage | Folders on disk under `runs/<id>/` | Postgres and S3 |
| 5 | Rooms | A library of room JSON files in `rooms/` (5 rooms), plus upload and download on the page; the form scales a room's totals | One room with what-if scene files (couldn't show different rooms) |
| 6 | Mesh | Uniform grid over the bounding box; Python picks air and source cells; `subsetMesh` cuts the room out | `snappyHexMesh` on STL surfaces (finer near objects, but slower and harder to make robust) |
| 7 | Physics | RNG k-ε, Boussinesq, no radiation; heat as volume sources; envelope heat in the cells along the wall | k-ω SST, `fvDOM` radiation, wall heat-flux boundaries |
| 8 | Comfort maths | `pythermalcomfort` (ISO 7730 PMV, ASHRAE 55 cooling effect) | Own implementation |
| 9 | Fans | Fixed velocity in the fan's disc (`vectorFixedValueConstraint`) at rated flow ÷ disc area | Momentum source (diverged on coarse cells); `meanVelocityForce` (crashed in parallel) |
| 10 | Ceiling diffusers | Radial throw (`cylindricalInletVelocity`, outward 2.5 × downward) | Straight-down jet (dumped cold air on people: PMV -6 under the diffuser) |
| 11 | Viewer | One `index.html`: three.js from a CDN for 3D, canvas heatmaps for top view and section (mobile defaults to top view) | three.js + ECharts (a second library for a heatmap a canvas draws) |
| 12 | Settling | Stop when the outlet temperature stays within 0.5 K over 400 iterations and the heat balance closes within 3% | SIMPLE residual targets (buoyant flows never reach them) |
| 14 | Seeing a run progress | Probe snapshots of temperature and speed every N iterations, plus a pipeline stepper | Write full fields every N iterations (100× the disk; needs `reconstructPar` per step) |
| 13 | Hosting | One `c7g.4xlarge` (Graviton, 16 vCPU / 32 GB), Terraform in `deploy/`, SSM port forward | `c7i.4xlarge` (x86; needs a cross-built image from an Apple-silicon Mac) |

## How it fits

```mermaid
flowchart LR
    U["You (browser)"] -- "localhost:8090<br/>or SSM port forward" --> W["index.html<br/>form + slice viewer"]
    W -- "POST /estimate" --> A["main.py (FastAPI)"]
    W -- "POST /runs, GET /runs/{id}" --> A
    A --> M["simulation/<br/>energy balance, comfort"]
    A -- "subprocess" --> O["simulation/case/<br/>OpenFOAM mesh + solve"]
    O --> R[("runs/&lt;id&gt;/<br/>on disk")]
    A --> R
    subgraph EC2["EC2 c7i.4xlarge (deploy/) or your laptop"]
        A
        M
        O
        R
    end
```

- **Nothing in the main app calls it or is called by it.**
- **Reused from the repo:** only conventions, namely the `resources/` folder shape, Python 3.14 +
  `uv`, and the three.js and ECharts libraries the console already uses.
- **Next step if adopted:** the scene model and comfort maths are kept free of FastAPI so they can
  move into `packages/` later.

## What it looks like

Desktop shows a 3D room with a coloured slice. Mobile shows a top-view heatmap with the actions
pinned to the bottom. Desktop and mobile ASCII wireframes are in [03](03-web-app.md), and
[mockup.html](mockup.html) shows both in a browser.

```text
┌──────────────────────────────────────────────────────────────────────┐   ┌──────────────────────┐
│ Hybrid cooling simulation   Scene [Reference ▾]  Mesh (●coarse)(fine)│   │ Hybrid cooling sim.  │
├────────────────────┬─────────────────────────────────────────────────┤   │ [Reference ▾]        │
│ SCENARIO           │ (●Temp)(Speed)(PMV)(PMV adj)  [0.6][1.2●][1.8]  │   │ (Temp)(Speed)(PMV)   │
│ Supply 2780 m³/h   │ ┌─────────────────────────────────────────────┐ │   │ ┌──────────────────┐ │
│ Temp 15 °C         │ │      3D room, slice coloured at 1.2 m       │ │   │ │ top-view heatmap │ │
│ Fans 4 on          │ │      ◇ diffuser  ◎ fans  ▪ people           │ │   │ │ ◇ ◎ ▪            │ │
│ People 24 ...      │ └─────────────────────────────────────────────┘ │   │ └──────────────────┘ │
│ ESTIMATE 18.6 °C   │ 15°C ■■■■■■■■■■■■ 30°C                          │   │ Mean 19.4 │ Max 1.08 │
│ PMV −0.9 / −1.2    │ Mean 19.4 │ Max 1.08 m/s │ PMV −0.6 │ ±0.5 41% │   │ Runs ...             │
│ [ Run CFD ]        │ RUNS: ● Reference fine ✓  ◌ Supply 1800 62%     │   ├──────────────────────┤
└────────────────────┴─────────────────────────────────────────────────┘   │ [Scenario] [Run CFD] │
                                                                           └──────────────────────┘
```

## Parts

1. [01-comfort-model.md](01-comfort-model.md): room model, energy balance, comfort
2. [02-solver.md](02-solver.md): case builder, OpenFOAM run, post-processing
3. [03-web-app.md](03-web-app.md): FastAPI routes and the web page
4. [04-deploy.md](04-deploy.md): Docker, EC2 Terraform, the folder's README
5. [05-validation.md](05-validation.md): reference room, what-if scenes, checks
6. [06-rollout.md](06-rollout.md): PRs and demo checklist
7. [07-steps.md](07-steps.md): watching a run in steps (pipeline stepper, iteration snapshots)

Progress: [progress.md](progress.md).
