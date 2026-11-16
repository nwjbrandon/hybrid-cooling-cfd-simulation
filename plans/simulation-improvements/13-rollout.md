# 13. Rollout

## PRs

CI doesn't build or test this project, so each PR is checked by hand: `uv run pytest`,
`./lint.sh`, the image build, the OpenFOAM smoke test in the container, and the replay check from
[11](11-replay.md).

Each row lists the changes (C-numbers from the README table) the PR implements, the PRs it needs
first, new Python dependencies, and data to fetch before starting. Every C-number appears in exactly
one PR, except where a row says "part".

| PR | Parts | Changes | Needs | New deps | Data to fetch first | Can demo |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | [01](01-room-files.md) YAML loader and migration; [11](11-replay.md) format versions, compatibility rule, replay fixtures | C1, C59 | — | `ruamel.yaml` | — | Library loads from YAML; old runs replay |
| 1b | [01](01-room-files.md) templates, patterns, vars, named scenarios; `check`/`resolve`/`render` CLI; YAML pane with live 3D preview. Ships templates for meeting room, open office and classroom only; components, library models, bodies, openings and scenario matrices come with their PRs (10, 8, 9) | C79, C80, C82, C83 (named scenarios), C84 | 1 | `matplotlib` (render) | — | A new office variant in ten lines, previewed live; **Run all scenarios** |
| 1c | [01](01-room-files.md) 3D room editor with YAML round trip | C85 | 1b | — | — | Draw a room and place devices without typing |
| 2 | [06](06-comfort.md) comfort fixes; CE lookup table ([12](12-performance.md)) | C29–C36, C66 | 1 | `scipy` | — | Same runs, corrected comfort |
| 3 | [02](02-mesh-and-solver.md) buoyancy production, SIMPLEC and relaxation schedule, convergence and monitors, per-return patches, y+ report, realizable option, inlet length | C2–C5, C7, C9, C61 | 1 | — | — | Office converges to 1 % |
| 4 | [02](02-mesh-and-solver.md) graded grid, GCI, uncertainty CLI | C6, C8, C71 | 3 | — | — | Office GCI table |
| 4b | [17](17-3d-replay.md) true 3D replay: full-resolution volume probes (level of detail for huge rooms), binary volume files, layers (slices, surface, flow, particles, points, clip), camera presets, video export, backfill | C111–C117 | 1, 4 | — | — | Watch the cool zone form and the fan jets in 3D through a run |
| 5 | [04](04-devices.md) diffusers (momentum, box), fans (thrust, swirl, hub, speeds), per-diffuser supply; V6, V11 | C14–C19, C68, C69, C72, part of C57 | 4 | — | Liu et al. 2018 (Dryad doi:10.6078/D1V67R); Buckle et al. 2026 (figshare, by hand) | Office matches the consultant's speed and PMV bands |
| 6 | [03](03-heat-and-envelope.md) heat split, wall and glazing patches, sun patches; [06](06-comfort.md) per-point MRT and the new metrics (they need wall temperatures) | C10–C13, C37 | 4 | — | — | Wall-side warming; MRT and draught maps |
| 7 | [10](10-validation.md) V2–V5, V7, V12; turbulence-model decision; `validation` pytest marker | C56, C58, part of C57 | 3, 6 | — | Annex 20 measurements (XLS from Aalborg, see [10](10-validation.md)); digitise Blay (from [Zhang07]), Wang09, Chen98, Chen20, ChenGorle22 profiles | Validation plots |
| 8 | [05](05-people-and-openings.md) people P1–P2, crowds, CO₂/age/moisture, openings O1–O2, door formulas, air curtains; V8, V9 | C21–C28 (O3 transient part of C27 in PR 16), C70, C78, part of C57 | 4, 6 | — | Steckler 1982 profiles (in the saved PDF); Sankaran 2024 and Licina 2014 (by hand) | Open-door scenario; CO₂ map |
| 9 | [09](09-design-tools.md) checks, sweeps and scenario matrices, minimum supply, fan-first preset, report | C49–C53, C73, rest of C83 | 2, 4, 8 | — | — | One-click report for the office |
| 10 | [04](04-devices.md) duct network; [07](07-facilities.md) room model (levels, systems), equipment library, components, mid-size rooms, WBGT/UTCI | C20, C38 (mid-size rooms), C39, C40, C44, C81 | 5, 1b | — | Maker throw tables (Price, TROX, Halton) | Office floor with an uneven duct |
| 11 | [07](07-facilities.md) DXF import (the editor is PR 1c) | C41 | 10 | `ezdxf` | A sample DXF plan | A room from a drawing |
| 12 | [12](12-performance.md) profiling, warm starts, GAMG and precision, scaling, binary I/O and mesh cache, memory, fast preview and GPU LES evaluations | C60, C62–C65, C67, C75, C76 | 4 | `psutil` | — | Before/after table |
| 13 | [07](07-facilities.md) airport rooms, `facility` preset, viewer tiles, bigger hardware; V10 | C38 (airport rooms), C42, C43 | 10, 12 | — | Liu 2009 (saved) | Departure hall run |
| 14 | [08](08-terminal.md) network (level A) and drill-down (level B) | C45, C46, C77 | 8, 10, 13 | — | — | Terminal view, drill into the hall |
| 15 | [08](08-terminal.md) whole-terminal CFD on a cluster (level C) | C47, C48 | 13, 14 | — | — | Whole terminal |
| 16 | [05](05-people-and-openings.md) transient doors (O3); [09](09-design-tools.md) calibration and surrogate | rest of C27, C54, C55, C74 | 8, 9, 12 | surrogate libraries, chosen then | Sensor data from a real room; BEAR-CFD | When data exists |
| 17 | [14](14-aircraft.md) cabin sections, air properties, slot strips, gaspers, ASHRAE 161 checks; A1–A4 | C86–C93, C97 (A1–A4) | 1b, 4, 5, 8 | — | Digitise Liu12a/Liu13, ZhangZ09, Lange22 figures | A narrow-body section in cruise |
| 18 | [14](14-aircraft.md) pull-down model, PCA sizing, gate snapshots; aircraft–bridge–holdroom in the terminal network; A5 | C94–C96, C97 (A5) | 14, 17 | — | — | A heat-soaked cabin cooled at a Singapore gate |
| 19 | [15](15-vehicles.md) bus and train cars: sections, air systems, crowds, doors at stops, routes, air curtains; B2–B6 | C98 (bus, train), C99, C102–C104, C107, C108 (B2–B6) | 8, 17 | — | Woodward 2022 (by hand) | An MRT car through underground and elevated stops |
| 20 | [15](15-vehicles.md) cars: body cut shapes, solar ray cast, speed-dependent outside h, equivalent temperature, vehicle pull-down; B1 | C98 (car), C100, C101, C105, C106, C108 (B1), C110 | 17, 18 | — | Buy ISO 14505-2 (T_eq constants) | A parked car in Singapore sun cooled on the move |

C109 (radiation solver variant) is recorded but not scheduled. C23 and C31 change nothing in code.

After PRs 3, 5 and 6, re-run the validation table in `how-it-works.md`; each changes the numbers.

## Environments

| Step | Where | Check |
| --- | --- | --- |
| PRs 1–12 | Laptop, `docker compose up` | Tests, replay of fixture runs, office and meeting room by hand |
| PR 12–13 | AWS: `c7g.16xlarge` / `hpc7g.16xlarge` started per run | Scaling table; departure hall under 2 h |
| PR 15 | AWS ParallelCluster, 8–30 `hpc7g.16xlarge` nodes, started per run | Estimated cost shown and confirmed before each run |

## Cost

Rough on-demand prices to confirm before PR 13: `hpc7g.16xlarge` about US$1.7/h in us-east-1 (check
ap-southeast-1 availability; fall back to `c7gn.16xlarge`). A level-C run of 100 M cells on 20 nodes
for 12 h is about 20 × 12 × 1.7 ≈ US$400 plus storage. The page shows this estimate before a run
starts. Cost Explorer filtered on the project tag weekly while clusters exist.

## Undoing it

| Step | Roll back |
| --- | --- |
| Any PR | Revert it; format versions mean runs written by it still open after a revert of later PRs, as long as the reader for that version stays |
| Cluster | `pcluster delete-cluster`; Terraform for the cluster in `deploy/cluster/` with its own state |
| Bigger instance | Stop it; `terraform destroy` in `deploy/` |
