# Hybrid cooling simulation

This demo simulates how a room is cooled by supply air diffusers and fans, and how comfortable
people in it feel. Pick a room, change the scenario (supply air, fans, people, lights, weather),
and you get:

- an instant estimate of the room's temperature and comfort, as you type;
- a full CFD (computational fluid dynamics) run on request: temperature, air speed and PMV
  comfort on slices through the room, in 3D, from above and as a vertical section.

It runs OpenFOAM in one container, on your laptop or on one EC2 instance. How the simulation
works is in [How the simulation works](how-it-works.md). Where this project came from, and how it
could join the EngDevt DT console, is in [Notes on the original repository](repo-notes.md). The plan it
was built from is in [plans/](plans/hybrid-cooling-simulation/README.md).

## Before you begin

1. Install Docker Desktop and give it at least 4 CPUs and 8 GB of memory (**Settings** >
   **Resources**). More CPUs make CFD runs faster.
2. To run the tests or change the code, install [uv](https://docs.astral.sh/uv/).
3. To deploy to AWS, install the AWS CLI, its
   [Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html)
   and Terraform 1.6 or later.
4. From the repository root, copy the settings file:

   ```bash
   cp .env.example .env
   ```

   | Variable | Default | What it sets |
   | --- | --- | --- |
   | `SIMULATION_MAX_CORES` | every core Docker gives the container | Most MPI ranks per CFD run; a run uses at most one per 2,000 cells |
   | `SIMULATION_PORT` | `8090` | Port the page listens on, on `127.0.0.1` only |
   | `AWS_PROFILE`, `AWS_REGION` | none, `ap-southeast-1` | Used by the AWS steps only |

## Run it on your laptop

1. Build and start the container from the repository root. The first build downloads the
   OpenFOAM image, about 1 GB.

   ```bash
   docker compose up --build -d
   ```

2. Open <http://127.0.0.1:8090>.
3. Stop it when you're done. Runs are kept in `runs/` for next time.

   ```bash
   docker compose down
   ```

The OpenFOAM image is built for both arm64 (Apple silicon) and x86-64, so it runs natively on
either.

## Use the page

1. Pick a room from **Room**. Its description, size and devices show on the left, and the 3D view
   shows its layout: blue supply diffusers, grey returns, teal fans, red people zones.
2. Change the **Scenario** fields. The **Instant estimate** updates as you type: the room
   temperature if the air were perfectly mixed, PMV in still air and near the fans, the cooling
   capacity left, and where the heat comes from.
3. Pick a mesh (**Coarse**, **Medium** or **Fine**) and press **Run CFD**. The run is queued and
   shows its stage and progress under **Runs**. One run goes at a time.
4. Press **Watch** on the run. The form switches to that run's room and scenario, and the view
   follows the run step by step (see [Watch a run in steps](#watch-a-run-in-steps)); a finished
   run opens at its final result.
5. Explore the results:
   - **3D**, **Top view** or **Section** (a vertical cut through the first supply diffuser).
   - **Temperature**, **Air speed**, **PMV ISO** (ISO 7730 at the local air speed) or **PMV
     ASHRAE** (ASHRAE 55-2023 with the cooling effect of moving air, the fairer score near fans).
     Cells outside a model's range (over 1 m/s for ISO 7730, over 2 m/s for ASHRAE 55) are
     hatched ▨ rather than scored.
   - The height of the slice: 0.6 m (seated), 1.2 m (seated head), 1.8 m (standing head) or
     2.5 m (above the occupied zone, so it shows no comfort share).
   - **Arrows** shows the air's direction on the top view and section.
6. Read the cards and chips under the view: the air temperature and speed at that height, the
   share in ISO 7730 categories A, B and C (PMV within ±0.2, ±0.5, ±0.7) and within ASHRAE 55's
   ±0.5, each with the share out of the model's range; the consultant's ±1 for comparison;
   whether the run settled; and whether the heat the supply removed matches the heat put in.

The address bar keeps the run, step, view, field and height, so you can send someone a link to
exactly what you're looking at.

## Watch a run in steps

Every run can be followed through the six stages of the method, while it runs or afterwards.

1. Start a run, then press **Watch** on it under **Runs**. Every run has **Watch**: a run that is
   going is followed live, and a finished, stopped or failed run shows the steps it reached.
2. The stepper above the view shows the six steps. A tick marks a finished stage, a dot the stage
   in progress, and each shows how long it took. Click a step to see it:

   | Step | What you see |
   | --- | --- |
   | **Room and loads** | The layout, and every heat source with its watts for this scenario |
   | **Grid** | The uniform grid of cubes over the room, drawn over the top view or section |
   | **Air cells and sources** | Which cells are air, removed, or carry people, lights, equipment, wall heat or a fan |
   | **Mesh and openings** | The supply and return openings, and how many faces each became |
   | **Solve** | Temperature and air speed every few hundred iterations, and the outlet temperature settling |
   | **Comfort** | The final result with PMV by ISO 7730 and by ASHRAE 55 |

3. In **3D**, during **Solve** and **Comfort**, the **Layers** panel adds the room's air in 3D,
   recorded at every snapshot (every air cell up to 250,000, every n-th cell per axis above):

   | Layer | Shows |
   | --- | --- |
   | Slices | All four heights at once, as well as the chosen one |
   | Surface | Where the air crosses a temperature or speed you pick: watch the cool zone grow |
   | Flow | Streamlines from every diffuser and fan, coloured by speed |
   | Particles | Particles carried by the air (not on phones) |
   | Points | Every recorded cell above a threshold you pick, coloured by the field |
   | Clip | A plane that cuts everything, to look inside |

   **Iso**, **Top**, **Section** and **Seat** move the camera; **Export video** plays **Solve**
   from the start and saves it as a WebM file. The layers you turn on go into the link. Runs made
   before the 3D replay show their slices only; if a run still has its `case/` folder,
   `docker compose exec simulation /openfoam/run /app/.venv/bin/python -m simulation.case.backfill_volume RUN_ID`
   adds its final result in 3D.
4. In **Solve**, press ▶ to play the snapshots, or drag the slider to step through them. While the
   run is going, **Follow the run** keeps the view on the newest snapshot; untick it to look back.
   The chart below shows the outlet air temperature by iteration against the estimate (dashed),
   with a line at the snapshot on screen.

Snapshots hold temperature and air speed only: comfort is scored once, on the final result. A
coarse run keeps about 25 to 40 snapshots with their 3D volumes: about 2 MB for the meeting room.

Meshes are graded: small cells at diffusers, grilles and fans and in the occupied zone, larger
above (coarse 15/25/35 cm, medium 10/20/30 cm, fine 6/12/20 cm). How long a run takes, with 10
cores on an Apple M-series laptop (measured on 2026-11-17, laptop also busy):

| Room | Coarse | Medium | Fine |
| --- | --- | --- | --- |
| Meeting room | 7,888 cells, 36 s | 17,908 cells, 2.2 min | 67,296 cells, 10 min |
| Office | 42,912 cells, 7.7 min | about 100,000 cells | about 400,000 cells |

[How the simulation works](how-it-works.md#validation) has every room's results, and the grid
convergence of the meeting room. Use coarse for live demos and medium or fine on the EC2 instance.

## Run a room from the command line

To run a simulation without the page, for example to prepare fine runs before a demo:

```bash
docker compose exec simulation simulate office-level-6 --mesh fine --cores 8
```

`simulate` takes a room id from `rooms/` or a path to a room file inside the container, and
prints the run's summary when it finishes; `--scenario NAME` runs one of the file's named
scenarios, and `--warm-start RUN_ID` starts from a finished run of the same room and mesh
(about 1.3 times faster for a scenario change; it starts cold if the mesh differs). The run
also appears on the page. A run uses one MPI rank per 10,000 cells, up to `--cores`; the page
runs small runs side by side. A run that wouldn't fit in memory is refused before it starts.

Design questions take several runs (results in `runs/sweeps/` and under **Sweeps** on the page):

```bash
docker compose exec simulation /app/.venv/bin/python -m simulation.sweep minimum office-level-6
docker compose exec simulation /app/.venv/bin/python -m simulation.sweep fan-first office-level-6
docker compose exec simulation /app/.venv/bin/python -m simulation.sweep run sweeps/office-flow.yaml
```

`minimum` finds the lowest supply flow that keeps the room at or below 26 °C and not warm (at
most five CFD runs); `fan-first` compares 24 °C without fans against 26.5 °C with them; `run`
runs every combination in a sweep file (see `simulation/sweep.py`). Every finished run has a
printable report: **Open the report** under its results.

## Doors in time, sensors and the surrogate

```bash
# A door opening and shutting (transient): air let in per cycle against the formula
docker compose exec simulation /openfoam/run /app/.venv/bin/python -m \
  simulation.case.transient_doors gate-holdroom --door "Aerobridge door" \
  --open-s 8 --closed-s 22 --cycles 3 --case /app/runs/door-cycles
# Sensor readings (CSV: time, x, y, z, T, and optionally sensor, RH, speed) against a run
uv run python -m simulation.calibration compare runs/RUN_ID loggers.csv
# Tune a scenario input to the sensors with CFD runs (one per input per step, plus one)
docker compose exec simulation /app/.venv/bin/python -m simulation.calibration \
  calibrate meeting-room /app/runs/loggers.csv --param supply_c:16:1:12:22
# A surrogate from a room's finished runs on one mesh (a sweep), then a prediction
uv run python -m simulation.surrogate build meeting-room --mesh coarse
uv run python -m simulation.surrogate predict meeting-room --set supply_c=17
```

`calibrate` prints the tuned values and a scenario line to paste into the room file, commented
with the dataset and date. Once a room has a surrogate, the instant estimate also shows its
occupied temperature, with its error on runs it hadn't seen; outside the range of its runs it
says to run CFD instead.

## An aircraft at the gate

```bash
# A heat-soaked cabin cooled by PCA: the cabin against time, the PCA supply needed,
# and the surfaces' heat at chosen minutes
uv run python -m simulation.cabin_pulldown --outside-c 40 --soak-c 50 --supply-c 15
# The same minutes as steady CFD of the narrow-body cabin section
docker compose exec simulation /openfoam/run /app/.venv/bin/python -m \
  simulation.cabin_pulldown --snapshots 5,30 --cfd cabin-narrow-body --cores 4
```

`rooms/cabin-narrow-body.yaml` is a four-row cabin section (`cruise` sets 75 kPa cabin air);
the demo terminal has an aircraft boarding at gate 1 through its jet bridge.

## Buses and trains

```bash
# A bus or train car along a route: the car's air and CO2 at every stop
uv run python -m simulation.route city-bus rooms/routes/bus-sample.yaml
uv run python -m simulation.route mrt-car rooms/routes/mrt-sample.yaml
# One stop in CFD, every door opening and shutting together
docker compose exec simulation /openfoam/run /app/.venv/bin/python -m \
  simulation.case.transient_doors city-bus --door "Front door" --door "Rear door" \
  --open-s 20 --closed-s 120 --cycles 1 --case /app/runs/bus-stop
```

`rooms/city-bus.yaml` and `rooms/mrt-car.yaml` are vehicle sections (`at-stop` and
`at-platform` open the doors for a steady run). A route file lists `stops`, each with
`dwell_s`, `travel_s` and `platform_c` (or `platform: underground` / `elevated`), and optional
`doors` to open.

## Cars

`rooms/small-car.yaml` is a car cabin held at 24 °C; `parked-sun` traces 900 W/m² of sun
through its glass and `driving` adds 50 km/h. Each occupant's summary lists the equivalent
temperature of seven body segments and the whole body, with the vote it predicts. A car is a
box with `body` cuts (`{name, plane: xz or yz, polygon, extent}`) and `glazing` panels
(`{name, corners: four [x, y, z], transmittance}`); a scenario sets `sun_w_m2`,
`sun_azimuth_deg`, `sun_altitude_deg` and `speed_kmh`.

## A whole terminal

A terminal file (`rooms/terminals/demo-terminal.yaml`) places room files side by side and pairs
their doors; **Terminal view** on the page (or `/terminal`) shows it. Each space is a well-mixed
zone (two, occupied and roof, when it is over 6 m tall), joined to its neighbours and outdoors at
its openings, and the whole network solves in a few tens of milliseconds, so the plan recolours
as you change the outdoor temperature, the people or how far each door is open. Spaces short of
capacity, too warm or over-cooled are listed. Click one and **Run CFD of this space** to drill
down: the run takes the air beyond each opening (temperature, CO₂, pressure) from the network,
and once it finishes the network uses its result for that space. From the command line:

```bash
uv run python -m simulation.terminal_drill network rooms/terminals/demo-terminal.yaml
docker compose exec simulation /openfoam/run /app/.venv/bin/python -m simulation.terminal_drill \
  drill /app/rooms/terminals/demo-terminal.yaml arrivals --mesh facility --cores 8
```

`drill` alternates CFD and network until the flows through the space's openings change by less
than 5 % (at most `--passes`, default 3). A terminal file lists `spaces` (`id`, `room`, `origin`,
optional `scenario` and `pressurisation_m3_h`), `connections` (`from: space.Opening`, `to:
space.Opening` or `outdoors`, optional `state: {open_fraction}`), `systems` (a supply temperature
for the spaces a unit serves) and `scenarios`. Paired openings must match in size within 5 cm
and meet within 0.5 m; an opening that says `connects_to` a space must be paired. The demo's
twelve spaces are invented, like its rooms.

**Several storeys.** A space's `origin` z is the floor it stands on, so spaces can stand over one
another: `rooms/terminals/multi-storey-terminal.yaml` has arrivals and the baggage reclaim on the
ground, departures and security on the first floor (+6.5 m), a lounge on the second (+12 m) and a
central escalator hall through all three, open to each floor. Spaces may not overlap, and one
over another must leave a floor of at least 0.2 m between them (the loader says which). Floors
connect through a space that runs through them, like the escalator hall: an opening is a door
or open side in a wall, at its own height, so the network's stack effect between floors comes
out of each opening's absolute height. **Terminal view** shows one floor at a time (**All**
draws every storey). In the whole-terminal case the floors between storeys and the volume over a
low space are solid, and each wall between two spaces covers only the heights both have; stacked
spaces' outlines must run along x and y. The multi-storey demo's whole case is 2.9 M air cells on
the `facility` mesh, about 12 GB, more than Docker's default 8 GB on a laptop: drill into its
spaces locally and run the whole case on the cluster or a bigger machine.

## Add a room

Each room is one YAML file. Put it in `rooms/` to add it to the library (the folder is mounted
into the container, so restart the page to see it), or press **Load room file…** on the page to
try it without saving it. **Download room** saves the room you're looking at as YAML, so the
easiest start is to download a library room and edit it. JSON room files still load.

A room file in YAML, shortened from `rooms/meeting-room.yaml`:

```yaml
# yaml-language-server: $schema=room.schema.json
id: meeting-room
name: Meeting room
footprint: [[0, 0], [6, 0], [6, 4], [0, 4]]
height_m: 2.8
supplies:
  - name: Ceiling diffuser
    centre: [1.5, 2, 2.8]
    size: [0.6, 0.6, 0]
    flow_m3_h: 600   # comments can give the basis of an assumed value
    temperature_c: 16
returns:
  - {name: Return grille, centre: [5.2, 2, 2.8], size: [0.6, 0.6, 0]}
```

The first line points VS Code's YAML extension at `rooms/room.schema.json`, which gives
completion and errors as you type. After changing the `Room` model, regenerate the schema with
`uv run python -m simulation.room_schema` (a test fails if it's stale). Files over 1 MB, and
YAML anchors, aliases and tags, are refused, because uploads aren't trusted. A file that doesn't
validate is rejected with the line of each problem.

### From a floor plan (DXF)

A big room is quicker to start from its drawing. **Load room file…** also takes a `.dxf` plan:
it asks for the ceiling height and opens the room for review. From the command line:

```bash
uv run python -m simulation.import_dxf rooms/plans/sample-office.dxf --height 3 \
  --id sample-office --devices devices.csv -o rooms/sample-office.yaml
```

What is read, by layer: `ROOM` (one closed outline: the footprint), `COLUMNS` (closed outlines
or circles: full-height obstacles), `OBSTACLES` (`--obstacle-height`, 1.1 m), `DOORS` (lines on
a wall), `SUPPLIES` and `RETURNS` (block inserts, points or circles, at the ceiling) and `VOIDS`
(holes in a `--level` slab). Rename layers with `--layer columns=S-COLS`. A supply block named
after a library diffuser (`titus-tms-600`) uses it, and block attributes `NAME` and `FLOW`
(m³/h) name it and set its flow. A device list CSV (`name,kind,x,y,z,model,flow_m3_h`) adds
devices or replaces the drawing's by name. Units come from the drawing (millimetres when it
doesn't say), and the plan is moved so its lowest corner is at (0, 0). A plan has no loads:
add people, heat sources and external walls before running. `scripts/make_sample_plan.py`
writes the sample plan.

### Building rooms quickly

A room file can start from a template and change only what differs, place repeated objects with
patterns, use variables, and carry named scenarios. The loader resolves all of it into an
ordinary room, so runs and replays never see templates or patterns.

```yaml
extends: templates/open-office.yaml       # 12 × 8 × 3 m office: diffusers, desks, lights
id: office-level-7-east
name: Office, Level 7 east wing
vars: {width: 18, depth: 10}              # the template's layout follows these
fans:
  - pattern: {line: 3, spacing: 6, origin: [3, 5, 2.7]}
    item: {name: Ceiling fan, diameter_m: 1.2, flow_m3_h: 6000}
scenarios:
  no-fans: {fans_on: 0}
  rearranged: {room: {obstacles: {remove: [Desk cluster 2-2]}}}
```

- **Templates** (`extends`): maps merge key by key; a list is replaced, or changed with
  `{add: [...]}`, `{remove: [names]}` or `{set: {name: {changes}}}`; `null` deletes a key and
  `remove: [fans]` at the top drops a whole list. Starter templates are in `rooms/templates/`.
- **Patterns**: any object list takes `{pattern: {...}, item: {...}}` with `grid`, `line`,
  `rows` (seating with aisles), `along_wall` or `fill` (by density). Copies are named with their
  index (`Diffuser 1-3`), so they can be removed or changed by name.
- **Variables**: `vars` and `${...}` expressions with numbers, `+ - * /`, brackets, `min`, `max`
  and `round`. They are parsed, never run as code.
- **Scenarios**: `scenario` overrides the defaults; each entry under `scenarios` is a named
  what-if, which can also change the room. Pick one with **Scenario** on the page, or press
  **Run all scenarios** to queue one run per scenario.

**Edit room** opens the file beside the 3D view: the room, the estimate and the cell count update
as you type, mistakes are underlined with their line, and **Save to library** writes it to
`rooms/` (under a new id; it won't overwrite another room's id).

You can also build the room without typing. In edit mode the view switches to the top view:

- **Add** places a diffuser, return, fan, obstacle, people, lights or equipment in the room's
  middle; **Draw footprint** takes corners by clicking (snapped to 0.1 m and to right angles;
  click the first corner or press Enter to finish); **Height** sets the ceiling.
- Click an object to select it; drag it (0.1 m snap) or nudge it with the arrow keys (Shift for
  1 m); change it in **Properties**; Delete removes it; **Repeat as grid/line** turns it into a
  pattern.
- **Undo** and **Redo** (or Ctrl/Cmd+Z, Shift+Ctrl/Cmd+Z) step through these edits.

Every edit is written back into the YAML on the server, keeping its comments, `extends`, `vars`
and patterns. Moving a copy made by a pattern moves the whole pattern, and changing its properties
changes every copy; changes to an object from a template are written as `set`, `remove` or
`add` in your file. From the command line:

```bash
uv run python -m simulation.rooms check rooms/office-level-7-east.yaml     # errors, warnings
uv run python -m simulation.rooms resolve rooms/office-level-7-east.yaml   # the resolved room
uv run python -m simulation.rooms render rooms/office-level-7-east.yaml -o room.png
```

Warnings flag what is valid but probably wrong: a diffuser past a wall or off every surface,
diffusers under 0.5 m apart, people inside an obstacle, and a mesh over 3 M cells.

### Fields

Coordinates are metres. `x` and `y` are on the floor, from a corner of the footprint, and `z` is
up from the floor. Every object is a box given by its `centre` and `size`; give a diffuser or
grille a size of 0 in the direction it faces, and put its centre on the surface.

| Field | What it is |
| --- | --- |
| `id`, `name`, `description` | Unique id (the file name without `.yaml`), and what the page shows |
| `footprint` | The floor outline, as `[x, y]` corners in order; any shape that doesn't cross itself |
| `height_m` | Floor to ceiling |
| `supplies` | Diffusers: `centre`, `size`, `flow_m3_h`, `temperature_c` (each diffuser keeps its own; the scenario moves them all), `kind` (`ceiling_4way`, `swirl`, `slot`, `grille`, `nozzle`, `displacement`, `floor_swirl`, `floor_tile`), `effective_area_m2` (the catalogue's free area, which sets the jet's momentum), `discharge_angle_deg`, and for slots and nozzles `throw_m` or `throw_constant`. Older files' `throw: radial` is a 4-way ceiling diffuser and `straight` a grille. `model` names a diffuser in `library/diffusers/` (its kind and catalogue free area fill in; anything set here wins); `system` names its air-handling unit |
| `returns` | Return or exhaust grilles: `centre`, `size`; at least one |
| `fans` | `centre`, `diameter_m`, `flow_m3_h`, `direction` (default straight down `[0, 0, -1]`), `power_w`, `kind` (`disc`, `ceiling`, `hvls`, `bladeless`), and `speeds`: `[{name, thrust_n, swirl_n, flow_m3_h, power_w, reverse}]`, the thrust per speed setting from a measured speed (`python -m simulation.fan_calibration SPEED DISTANCE`). Without `speeds` the thrust is uncalibrated. `fan_model: fixed_velocity` on the room keeps the first plan's fans. `model` names a fan in `library/fans/` |
| `obstacles` | Solid blocks air can't pass: tables, counters, columns. A box by `centre` and `size`, or a `polygon` of `[x, y]` corners extruded over `z_m: [bottom, top]`, with optional `holes` (a round column, an L-shaped core). `walkable: true` makes its top a floor: the occupied zone is measured from it (raked seating) |
| `levels` | Floors above the ground: `name`, `z_m` (top of the slab), `thickness_m` (0.3), `outline` (the footprint when not given) and `voids` (polygons: an atrium, a stair well). The occupied zone is measured from each level |
| `components` | Ready-made groups from `library/components/` (`desk-cluster-6`, `seat-block-24`, `check-in-island`, `rack-row-10`): `model`, `at: [x, y]`, `rotate` (0, 90, 180 or 270) and a `name` prefix. They become obstacles, people, heat sources and fans |
| `ducts` | The supply ducts from the fan to every diffuser, so the network, not design shares, sets each diffuser's flow: `segments` of `{from, to, length_m, diameter_m or size: [w, h], fittings: [{kind, k}], terminal}` (a terminal's `to` is a supply's name), optional `fan_curve: [[m³/h, Pa], ...]`. Diffusers under 80 % of their share and ducts over 5 m/s are flagged |
| `systems` | Several air-handling units: `name`, `supply_c` (its supplies' temperature) and its own `ducts`. Supplies name theirs with `system`; one that doesn't belongs to the first |
| `semi_outdoor` | `true` for a concourse or hall open to outdoors: the summary also gives UTCI and indoor WBGT |
| `people` | Zones people are spread over: `centre`, `size`, `count`; `model` `box` (default), `bodies` (each person a block cut from the mesh, at `layout` or in a pattern; needs cells under 0.2 m) or `crowd` (`density_per_m2`, optional `crowd_drag`); `posture` `seated` or `standing`; `co2_l_s` and `moisture_g_h` per person |
| `heat_sources` | `kind` (`lights` or `equipment`), `centre`, `size`, `watts` |
| `external_walls` | Footprint edges facing outdoors: `edge` (edge from corner `edge` to the next), `u_value`, `window_fraction`, `window_u_value`, `solar_w` |
| `openings` | Doors and open sides on a wall: `name`, `centre`, `size` (0 across the wall), `kind` (`door_hinged`, `door_sliding`, `open_side`, `transfer_grille`), `state` (`open`, `closed`), `model` (`O2` meshes outside air beyond a door, the default; `O1` puts the boundary on the opening, the default for open sides), optional `air_curtain` (`speed_m_s`, `angle_deg`). A scenario's `door_states: {Door: open}` opens or closes them |
| `outdoor_c`, `rh_pct`, `met`, `clo` | Outdoor temperature, humidity, activity and clothing |
| `kind`, `section`, `periodic` | An aircraft cabin, bus or train car: `kind: cabin`, `bus` or `train_car`, its cross-section `section` as `[y, z]` points (floor, lining, bins, crown; cells outside are solid), and `periodic: true` to repeat the ends along x (a few identical rows standing for the cabin). Supplies with `gasper: true` run only in a scenario with `gaspers_on: true`; a scenario's `cabin_pressure_kpa` (75 at cruise) sets the air's density. Start from `rooms/templates/cabin-narrow-body.yaml` or `-wide-body.yaml` |
| `partitions`, `regions` | Thin internal walls along x or y with `gaps` (meshed as baffles), and named parts reported on their own: a whole terminal uses both |

Supplies and returns must sit on the floor, a wall, the ceiling or a cabin's lining, or the run stops and says
which one. The page rejects a file that doesn't validate and shows why.

## Deploy to AWS

The deployment is one EC2 instance (`c7g.4xlarge`: Graviton, 16 vCPU, 32 GB) and one ECR
repository, made by the Terraform in `deploy/`. The instance has no open ports: you reach the page
through an SSM port forward, so only people with access to the AWS account can see it.

### Before you begin

1. Sign in to the AWS account with the CLI, and set the profile and region:

   ```bash
   export AWS_PROFILE=PROFILE_NAME
   export AWS_REGION=ap-southeast-1
   ```

2. Check that the account has a default VPC in that region:

   ```bash
   aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[].VpcId'
   ```

### Create the instance and push the image

1. Create the instance and repository. The Terraform state stays in `deploy/` on your machine;
   keep it until you tear down.

   ```bash
   cd deploy
   terraform init
   terraform apply -var "region=$AWS_REGION"
   ```

2. Save the outputs for the next steps:

   ```bash
   INSTANCE_ID=$(terraform output -raw instance_id)
   REPOSITORY=$(terraform output -raw ecr_repository_url)
   cd ..
   ```

3. Build the image for arm64 and push it. On an Apple-silicon Mac the image is arm64 already; on
   an x86-64 machine `--platform` cross-builds it, which is slower.

   ```bash
   aws ecr get-login-password | docker login --username AWS --password-stdin "${REPOSITORY%%/*}"
   docker build --platform linux/arm64 -t "$REPOSITORY:latest" .
   docker push "$REPOSITORY:latest"
   ```

4. Start the app on the instance. Wait 2 minutes after the first `apply` so that Docker is
   installed, then run:

   ```bash
   aws ssm send-command --instance-ids "$INSTANCE_ID" \
     --document-name AWS-RunShellScript \
     --parameters 'commands=["/opt/simulation/start.sh"]'
   ```

5. Open the port forward and leave it running:

   ```bash
   aws ssm start-session --target "$INSTANCE_ID" \
     --document-name AWS-StartPortForwardingSession \
     --parameters '{"portNumber":["8090"],"localPortNumber":["8090"]}'
   ```

6. Open <http://127.0.0.1:8090>.

To ship a code change, repeat steps 3 and 4. Runs on the instance are kept in
`/opt/simulation/runs`.

### Stop and start between demos

A stopped instance costs only its disk, about USD 5 a month. A running `c7g.4xlarge` costs about
USD 0.70 an hour in Singapore at on-demand prices (estimate; check the AWS price list).

```bash
aws ec2 stop-instances --instance-ids "$INSTANCE_ID"
aws ec2 start-instances --instance-ids "$INSTANCE_ID"
```

The app restarts with the instance. Open the port forward again after a start.

### Facility runs on a bigger instance

A departure hall on the `facility` mesh needs about 1.7 M cells and 8 GB, more than a laptop
or the demo instance gives a run. Set `facility_instance_type` (for example `c7g.16xlarge`, 64
vCPU and 128 GB; `hpc7g.16xlarge` exists only in some regions) and apply: Terraform creates a
second instance and leaves it stopped, so it costs only its 200 GB disk until a run. Then:

```bash
deploy/run-facility.sh departure-hall            # starts it, runs the room, stops it
```

The script stops the instance when the run ends, fails or is interrupted. Check the hourly
price of the type in your region before a run; results stay in `/opt/simulation/runs` on the
instance's disk.

### A whole terminal on a cluster

A whole terminal as one CFD run (level C) is tens of millions of cells. **Terminal view** shows
its size, nodes and hours; `deploy/cluster/` makes a cluster for one run and deletes it after:

```bash
terraform -chdir=deploy/cluster init && terraform -chdir=deploy/cluster apply   # once
deploy/cluster/run-terminal.sh rooms/terminals/demo-terminal.yaml
```

The Terraform keeps only a network, a bucket for runs, an image registry and a node policy
(storage costs only). `run-terminal.sh` needs the AWS CLI, `pcluster` (AWS ParallelCluster 3),
Docker with buildx and uv. It prints the plan and the cost at the region's on-demand price and
asks before creating anything; pushes the commit's solver image (once, never overwritten);
creates the cluster; runs the job (restart files every two hours, requeued after a node
failure); copies the results to `runs/RUN_ID`; prints each space against the network; and
deletes the cluster however it ends. Check that the region offers `hpc7g.16xlarge` first. To run
the merged case somewhere else, download it from the page (or `python -m
simulation.terminal_case write TERMINAL --out FILE`) and `simulate` it.

### Tear down

This deletes the instance, its runs, the repository and its images:

```bash
cd deploy
terraform destroy -var "region=$AWS_REGION"
```

## Test and lint

The tests need no OpenFOAM and no stores:

```bash
uv sync
uv run pytest
./lint.sh
```

One end-to-end test solves a small sealed room in OpenFOAM and checks that its exhaust
temperature matches the heat put in. It runs inside the container:

```bash
docker compose run --rm -v "$PWD/tests:/app/tests" simulation sh -c \
  'cd /app && uv run --no-sync --with pytest python -m pytest -m openfoam tests/case/test_openfoam_smoke.py'
```

The image has no test dependencies, so `uv` adds pytest for this run.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| `http://localhost:8090` shows a different app | Another program uses port 8090. Open `http://127.0.0.1:8090`, or set `SIMULATION_PORT` in `.env` and restart. |
| **Can't reach the simulation server** | Start the container: `docker compose up -d`. Check `docker compose logs simulation`. |
| A run fails with "doesn't touch a wall, floor or ceiling" | Move that supply or return so its centre is on a surface, with a size of 0 in that direction. |
| A run fails in the solver | Press **Log** on the run. A floating point exception usually means a very strong heat source in a few cells; spread it over a bigger box. |
| **Hit the iteration limit** chip | The flow kept moving: the results are a snapshot. Trust them if the energy balance is within about 5%. |
| Docker runs out of memory | Fine meshes of big rooms need several GB: give Docker more memory, or use a medium or coarse mesh. |
| A run stays queued | Another run is going. Stop it, or wait; one run goes at a time so it gets every core. |
