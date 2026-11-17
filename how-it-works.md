# How the simulation works

This page explains how the demo turns a room into temperatures, air speeds and comfort scores. It
covers the instant estimate, the CFD run, how comfort is scored, how a run is checked, and what
the model leaves out. To run the demo, see the [README](README.md).

There are two calculations:

- **The instant estimate** treats the room as one well-mixed volume of air. It runs in
  milliseconds on every change to the form, and says whether the cooling can cope.
- **The CFD run** splits the room into thousands of cells and solves for the air's velocity and
  temperature in each. It shows where it is warm, cold or draughty, which the estimate can't.

```mermaid
flowchart LR
    R["Room file (YAML)<br/>geometry, devices,<br/>heat sources"] --> L["Resolve loads<br/>(scenario totals<br/>spread over objects)"]
    S["Scenario<br/>(the form)"] --> L
    L --> E["Instant estimate<br/>heat balance + PMV"]
    L --> G["Grid and cell zones<br/>(Python)"]
    G --> M["Mesh<br/>blockMesh, subsetMesh,<br/>topoSet, createPatch"]
    M --> F["Solve<br/>buoyantBoussinesqSimpleFoam<br/>on N cores"]
    F --> P["Slices, comfort,<br/>summary"]
    P --> V["Viewer<br/>3D, top view, section"]
```

The page's **Watch** view follows a run through the same stages: **Room and loads** is
[the room and the scenario](#the-room-and-the-scenario), **Grid**, **Air cells and sources** and
**Mesh and openings** are [the mesh](#the-mesh), **Solve** is [settling](#settling), and
**Comfort** is [results](#results).

## The room and the scenario

A room file describes what is fixed: the footprint, the height, where each diffuser, return,
fan, obstacle, group of people and heat source is, and which walls face outdoors. The scenario
holds what you can change: the total supply flow and temperature, how many fans run and how
hard, how many people, how many watts of lights and equipment, and the weather and clothing.

`simulation/loads.py` applies the scenario to the room. Totals are spread over the room's objects
in proportion to their own values: doubling the supply flow doubles every diffuser's flow, and
60 people in a room drawn with groups of 10 and 30 become groups of 15 and 45. The first
`fans_on` fans run, each at the scenario's flow per fan. Each external wall gets a conductance in
W/K from its opaque and glazed areas:

```text
G = (A_wall - A_glass) × U_wall + A_glass × U_glass
```

### Halls and terminals

The library has five large spaces, all invented from typical published layouts with their
basis in the files: a departure hall (150 × 60 × 18 m, stratified cooling by long-throw
nozzles 5 m up), a check-in zone (displacement from the island bases), a baggage reclaim
hall (carousels and HVLS fans), a train concourse open at both ends (semi-outdoor, so UTCI
and WBGT) and a four-floor mall atrium round a central void. They run on the `facility`
mesh: 50 cm cells where people are and up to 2 m in the roof space, with a budget of
3 M cells (published terminal studies used about 3.1 M [Liu09]); a run over it is refused
with its estimated memory and hours. Devices get 25 cm, not 10: on a structured grid every
nozzle position refines a band across the whole hall.

A room taller than 6 m also gets slices at 5 m, mid-height and 1 m under the roof, and every
summary has `stratification`: the mean air temperature in 0.5 m bands (1 m in tall rooms)
and, for tall rooms, the roof space (top 2 m) against the occupied zone, which is what
stratified cooling is judged on.

The departure hall needs 1.7 M cells and about 8 GB on 8 ranks, over the laptop's limit, so
it is refused here and runs on the facility instance (`deploy/run-facility.sh`, README).

Two of the halls ran on the laptop (8 ranks):

| Room | Cells | Solve | Peak memory | Energy balance | Occupied zone | Roof space |
| --- | --- | --- | --- | --- | --- | --- |
| Check-in zone | 332,000 | 42 min, 6,000 iterations | 1.9 GB | +1.1 % | 22.4 °C | 24.1 °C |
| Mall atrium | 599,000 | 55 min, 4,000 iterations | 2.5 GB | +12.3 % | 23.1 °C | 27.4 °C |

The check-in zone stratifies as displacement should (22.5 °C at 0.5 m rising steadily to
24.3 °C at 11.5 m) and 92 % of the occupied cells are within PMV ±0.5, but it reached the
6,000-iteration limit without passing the settling test, though nothing was trending; the
panels at the island bases show draught up to 43 % close to them. The atrium did not settle
either: its monitors swung 0.16 K (15 %) and the result is the average over the last 1,500
iterations, with a 12 % energy imbalance, so its numbers are indicative only. The warm air
does collect under the roof (27.4 °C against 23.1 °C in the occupied zone, 4.3 K), and the
ground-floor diffusers dump. Its profile is by height above the ground, so in a building with
floors each band mixes a floor's occupied air with the void beside it (the drop at 6.5 m is
the first floor's cooled zone). The memory guard estimated 2.6 GB and 3.6 GB for the two
runs against the measured 1.9 GB and 2.5 GB, so on 8 ranks it errs on the safe side.

### The whole terminal

A terminal file places rooms side by side (`origin`) and pairs their openings (part 08). Two
levels are built:

**Level A, the network** (`simulation/terminal_network.py`). Each space is one well-mixed zone,
or two when it is over 6 m tall: an occupied zone up to the highest supply or 2 m over the
highest floor (at least 3 m), and the roof zone above it. The unknowns are each space's pressure
and each zone's temperature, solved together by Newton's method (SciPy's `root`), as CONTAM
does [WangChen07]:

- **Openings.** On each side the pressure falls with height by that air's density
  (Boussinesq, as the CFD takes it), so the flow is summed over 24 strips of the opening, each an
  orifice, `q = C_d dA √(2|Δp|/ρ)` with C_d 0.6. With the neutral plane at mid-height the
  strips add up to `(C_d/3) W √(g′H³)` [LaneSerff87, KielWilson89], and a pressure difference
  alone gives `C_d A √(2Δp/ρ)`; the tests check both within 2 % and 1 %.
- **Mass.** A space's supply less its return (`pressurisation_m3_h`, 0 by default) leaves by its
  openings. A group of spaces with no path outdoors has no pressure level of its own; its first
  space is held at 0.
- **Heat.** Per zone: gains (the radiant part of a roof-zone source and the sun through glass land
  on the floor), the envelope, the supply (all into the occupied zone), and air from each
  neighbour at that neighbour's temperature. In a tall space, air also moves between the zones:
  the net flow the occupied zone's mass balance needs, plus mixing both ways, a share of the
  supply (`mixing`).
- **CO₂** follows from the solved flows in one linear solve: people, each supply's recirculated
  share and the air from each neighbour.
- **Fans** raise the inside surface coefficient of the envelope: convection rises a median 47 %
  at top speed [Solmaz26], applied to the convective 2.5 W/m²K of ISO 6946's 7.7 W/m²K.

The demo terminal's 12 spaces and 17 connections solve in 20 to 50 ms, 50 spaces in a chain
well under a second. Each space reports its occupied and roof temperatures, load, spare capacity
(the supply's capacity at a 26 °C return, less the load), PMV in still air and at its fans, CO₂
and its pressure, and is flagged short, warm or cool. The total load equals every space's gains
and envelope plus the outdoor air's heat (a test checks it to 0.01 %). On the design day the
arrival hall is the problem space: the 20 m open side to the train concourse (semi-outdoor,
30 °C) lets in 18 m³/s and out 14 m³/s and holds the hall at 28 °C; the gates are over-cooled by
the airside unit's 15 °C.

**Level B, drill-down** (`simulation/terminal_drill.py`, **Run CFD of this space** on the
terminal page). The space runs as an ordinary CFD run; each opening to a neighbour becomes an O1
opening whose air beyond (temperature, CO₂ and pressure above still outdoor air at the room's
floor) comes from the network, which exchanges pressure, the most stable coupling
[WangChen07]; a door only partly open is narrowed to its open share. When the run finishes the
network takes back, for that space: the occupied zone against the exhaust (temperature and CO₂),
the air beside each opening against the exhaust, and, in a tall space, the roof rise, which sets
its mixing. The network solves again and the neighbours see the change. `drill` on the command
line repeats this until the network's flows through the space's openings change by less than
5 %.

The arrival hall was drilled on the facility mesh (296,000 air cells, 25 and 29 minutes of
solving on 8 cores):

| | Pass 1 | Pass 2 |
| --- | --- | --- |
| Network's occupied air before the run | 28.3 °C | 28.2 °C |
| CFD occupied zone (exhaust) | 27.4 °C (27.6) | 27.6 °C (27.6) |
| Roof rise in the CFD (top half less bottom half) | 0.2 K | 0.2 K |
| Exchange through the concourse opening: network, CFD | 10.7, 17.1 m³/s | 14.7, 19.5 m³/s |
| Each exit door: network, CFD | 0.45, 1.3 to 1.6 m³/s | 0.47, 1.1 to 1.5 m³/s |
| Energy balance | +8.3 % | -23.3 % |
| Change in the network's opening flows | 37 % | 4.8 % (stop) |

The network and the CFD agree on the occupied temperature within 0.9 K before coupling and
0.6 K after, inside the plan's 1 K. The flows don't agree: in the CFD about 8 to 13 m³/s comes in
net through the concourse opening and leaves by the exits and the reclaim door, which the
pressures the network imposes (0.3 to 0.6 Pa over outdoors) can't drive by themselves; the
nozzles' jets entrain air along the hall, momentum the network has no term for. For this space
the CFD's flows are the better answer. Both passes found the 8 m hall nearly mixed top to
bottom, which set the network's default mixing (50 times the supply). The second run's energy
balance is off by 23 %, with that much air passing through: treat drill-downs of spaces with
large through-flow as indicative until the opening heat accounting is checked (To verify).

The first attempts diverged and changed the CFD for every room: O2 door buffers now stop 1.5
door heights up with a wall on top (above), and every case carries a 30 m/s speed limit
(`limitVelocity`) for the first iterations. Without it the edges of the 20 m open side drew air
in at 10⁷ m/s by iteration 13 on one pass and not on another; with it the limit caps up to 0.5 %
of cells in the first few dozen iterations and none after about 60. A run still capped at the
end is red under **Run quality**.

**Level C, the whole terminal in one run** (`simulation/terminal_case.py`). The spaces join
into one room: its footprint is the union of theirs, each space's objects move to terminal
coordinates under their space's name, solid fills the volume over any space lower than the
tallest, every wall two spaces share is a **partition** (a zero-thickness baffle, as beside an
O2 door) with a gap at each paired opening narrowed to its open share, and doors to outdoors
stay openings. External walls keep their glazed and opaque areas although the joined room is
as tall as the tallest space. Each space is a **region** whose occupied air, speed, PMV and
CO₂ the summary reports, and `compare` sets them against the network. Rooms with ducts or
systems, or a space scenario that changes more than the supply temperature and people, are
refused for now.

Two rooms joined at a door ran this way on the laptop (2 cores, coarse): each room's occupied
air came within 0.8 K of the network's (22.5 against 21.6 °C, 25.0 against 24.3 °C), with the
energy balance at -2.2 %. The demo terminal is 42.6 M grid cells on the facility mesh, 11.5 M
of them air, so it runs on a cluster:

- **Sizing.** One core per 75,000 air cells on `hpc7g.16xlarge` nodes (64 cores, 128 GiB),
  hours from the laptop's measured 5 µs per cell and iteration (no Graviton run has checked
  it), serial meshing at the halls' pace and memory. The demo: 3 nodes, about 1 hour. Its
  coarse mesh (196 M grid cells) needs 274 GB to mesh on one node and is refused: meshing
  each space and joining them (the plan's per-space grids) is the way past that, not built.
- **Cost** is node-hours times the on-demand price, which the script looks up in the AWS price
  list rather than this code assuming one, and it asks before creating anything.
- **Restart files** every two hours by the measured pace (in hundreds of iterations, so the
  300 and 500 switches are written too; the last two kept). A job requeued after a node fails
  carries on from them (`--resume`): killed at iteration 775, the two-room case picked up at 701
  from its 700 files and finished normally.
- **Versioned images** (C48): one immutable image per commit in the registry; each run's
  summary records the image and OpenFOAM version it used.
- **The cluster** is made for the run with AWS ParallelCluster (Slurm, EFA, a placement group)
  and deleted after; Python runs on the nodes, every OpenFOAM tool through Apptainer from the
  run's image, the solver under `srun`. Written and validated, not applied.

### Ducts, systems, levels and the equipment library

**Ducts.** Without a duct network every diffuser gets its design share of the supply. With one
(`ducts:`, or one per air-handling unit under `systems:`), `simulation/duct_network.py` solves
the split: each segment loses `Δp = (f L / D_h + ΣK) ρ v² / 2`, with the Darcy friction factor
`f` from Haaland's formula (64 / Re when laminar) and the hydraulic diameter of round or
rectangular duct; a branch tee's K is referenced to the main's velocity just upstream of it,
every other fitting's to the segment's own. Flows at every node balance and every path from the
fan to a diffuser loses the same pressure; SciPy's `root` solves for the flows. The fan delivers
the scenario's flow, or follows its curve if the file gives one. A diffuser under 80 % of its
design share, and a duct faster than 5 m/s (noise), are flagged; `balance` finds the damper K
that brings every diffuser within 5 %. The solved flows then become the diffusers' flows in the
CFD, and the estimate panel lists them against design.

The two ducted rooms are invented layouts with textbook fitting K, so the numbers show the
method, not a real building. On Level 7 (one riser, three rows of four), the diffusers nearest
the riser get 79 % of design and the far ones up to 134 %. On the 50 × 30 m office floor (two
units, a main along the middle that steps down away from the core and branches north and
south), the diffusers fed straight off the main get up to 169 % and the far ends of the branches
73 %, which is the uneven split this room is there to show. In the CFD (coarse, 509,000
cells, 55 minutes on 6 cores, energy balance -0.9 %) it shows up in the comfort: the coolest
air under an overfed diffuser is 21.4 °C with draught up to 45 %, and under a starved one
25.7 °C with 24 % (occupied mean 25.5 °C). The ducted Level 7 office (95,000 cells, +0.1 %)
averages 24.9 °C.

**Systems.** Each unit has its own supplies, supply temperature (`supply_c`) and ducts. A
scenario's `supply_c` still moves every supply by the same amount, so a scenario that changes
one unit (`west-ahu-warm` on the office floor) does it through the room.

**Levels and polygons.** Obstacles can be polygons in plan, extruded between two heights, with
holes; levels are slabs with voids. The solid cells are the cells whose centres fall inside
(`simulation/case/solids.py`), and a slab's faces are grid lines, so even a thin slab is at
least one cell thick. The occupied zone (0.1 to 1.8 m) is measured from the floor under each
cell: the highest of the ground, a level's slab and the top of a `walkable` obstacle below it.
So on the lecture theatre's raked tiers the statistics count the air around seated heads, not a
layer at the room's floor, and on a level over an atrium the cells over the void belong to the
floor below. The mesh refines the 2 m above every floor.

**Equipment library.** `library/diffusers/` and `library/fans/` hold real products with the
source of every number in the file; a room names one with `model:` and anything it also sets
wins. Only published data goes in: the Titus TMS 600 throw table, and the TROX DLQ 600's free
area and pressure; a value the maker doesn't publish stays empty and the typical one is used
with a warning.

**Throw test (fails).** `python -m simulation.throw_test` puts one library diffuser at the
centre of a big heat-free room, isothermal as in ANSI/ASHRAE 70, and finds where the fastest
speed under the ceiling falls to each terminal velocity. The Titus TMS 600 (250 mm neck) at
257 L/s, with the typical free area (0.054 m²; Titus doesn't publish one):

| Terminal velocity | Catalogue | Coarse | Medium | Coarse, A_k = 0.2 m² |
| --- | --- | --- | --- | --- |
| 0.8 m/s | 1.8 m | 3.3 m (+82 %) | 5.0 m (+180 %) | 0.9 m (-51 %) |
| 0.5 m/s | 2.8 m | 5.5 m (+97 %) | 7.7 m (+176 %) | 3.4 m (+21 %) |
| 0.3 m/s | 5.3 m | 7.3 m (+37 %) | 8.7 m (+64 %, at the wall) | 6.4 m (+21 %) |

The finer mesh throws further, not closer: the coarse mesh's numerical diffusion was hiding
part of the gap. No single free area fits all three points, because the shape of the decay is
wrong: the model's 4-way diffuser blows four jets along the axes, while a square-cone diffuser
spreads air nearly radially, and a radial wall jet slows much faster. So the simulated speeds
near ceiling 4-way diffusers are too high and their jets reach too far; draught and dumping
near them are overstated. A radial model, or one fitted to the catalogue throw, is the open
fix (progress.md); results are in `validation/results/throw-*.json`.

`library/components/` holds groups (a cluster of six desks, a block of 24
seats, a check-in island, a row of ten racks with their fans) placed with `at` and `rotate`.

**Heat stress outdoors.** For a `semi_outdoor` room the summary adds UTCI (pythermalcomfort,
with the wind at 10 m taken as 1.47 times the speed at 1.1 m by the log law) and indoor WBGT
(`0.7 T_nwb + 0.3 T_g`, ISO 7243 without sun). The natural wet bulb is taken as the
psychrometric one from Stull's formula, which reads it a little low in still air, and the globe
temperature comes from the ISO 7726 relation between air, radiant temperature and air speed for
a 150 mm globe.

### Aircraft cabins

A cabin is a room with `kind: cabin` and a `section`: the cross-section in y and z (floor,
sidewall lining, overhead bins, crown) that cuts the cells along the fuselage (x), as the
footprint cuts them in plan. With `periodic: true` the two ends along x are a cyclic pair, so
a few rows stand for a long cabin, as the labs test 4 to 10-row sections [ZhangZ09, Lange22].
The section's corners are grid lines, so slot diffusers and returns sit on its faces; a device
faces whichever side of the lining is air. Cells one layer high in the staircased lining are
made solid: their vertical velocity solved to exactly zero and OpenFOAM's buoyancy source
divides by it.

Templates (`rooms/templates/cabin-narrow-body.yaml`, `-wide-body.yaml`, written by
`scripts/cabin_templates.py`): 4 rows at 0.79 m pitch, 3-3 in 3.6 m or 3-3-3 in 5.8 m (widths
the plan recalled, not checked against the makers' planning documents), slot diffusers on the
bins at 10 L/s a passenger, returns low on both sidewalls, a 0.66 L/s gasper under the bins
over the window and middle seats (on with `gaspers_on`), a seated 75 W passenger in every seat.

**Air at altitude.** With `cabin_pressure_kpa` the air's density follows the ideal gas law, its
viscosity Sutherland's law and its expansion 1/T, taken at 22 °C: 0.885 kg/m³ at 75 kPa, the
cabin pressure at 2,440 m [NRC02]. The heat sources, the envelope, the energy check and the
instant estimate all use it, so the same watts warm cabin air 35 % more: 0.25 kg/min of outside
air is 4.7 L/s at altitude and 3.5 L/s at sea level.

**Results per seat**: air at head and ankle and their difference, operative temperature, CO₂,
age of air and the fastest air at the head, with ASHRAE 161's limits as checks (operative 18.3
to 23.9 °C, at most 26.7 °C in flight; head to ankle under 2.8 K; seated air under 0.36 m/s, as
quoted by [NASEM26]). In-flight PMV is labelled "sea-level PMV" until a pressure correction
[Pang14] is in.

The narrow-body section in cruise (coarse, 4,500 cells) settled with the energy balance at
+1.0 % at cabin density, and the slot jets drive two counter-rotating vortices, one each side
(mean x-vorticity -1.2 and +0.9 1/s). The cabin is too warm, 26.9 to 28.7 °C operative at the
seats: 10 L/s a passenger at 0.885 kg/m³ lifts the air 8.4 K above the 18 °C supply, where the
same flow at sea level would lift it 6.2 K. The head-to-ankle difference is under 0.8 K, but
the air at every head is over 0.36 m/s on this coarse mesh: the slot jets are resolved
by few cells, so check draught on a finer one.

**Validation (A1 to A4) waits.** The MD-82 [Liu12a, Liu13], Purdue [ZhangZ09], DLR [Lange22]
and Tianjin [ZhangTJ20] papers print their measured profiles only in figures, without the
measuring points' coordinates, and the MD-82's cross-section only as a laser scan. What they
state in text: MD-82 first class 3.28 × 2.91 × 2.04 m, 565 m³/h at 20 °C; 72 % of 1,625 points
under 0.1 m/s when empty; occupied with 75 W manikins, 4 to 5 K head to ankle; RNG put 75 % of
each manikin's heat into convection. Purdue: 4 rows, 0.23 m³/s at 19.3 °C, 83 W heated boxes.
Those are the checks to run once the figures are digitised.

### Aircraft at the gate

**Pull-down** (`simulation/cabin_pulldown.py`): one cabin row as lumped nodes after Zaparoli
and de Andrade [Zaparoli03] (cabin air, seat, upper and lower fuselage wall, floor, under-floor
air, the wall joints), with their masses, heat capacities, U-values and areas. Two inputs the
paper doesn't print are assumed: the crown's solar absorptivity (1.0) and the flow, its stated
minimum of 0.012 kg/s a passenger. With them the paper's cool-down (50 °C soak, crown 60 °C,
40 °C outside, 1,200 W/m² sun, 15 °C supply) brings the cabin air below 25 °C at 1,690 s and
24.6 °C at 2,000 s; the paper reports it below 25 °C after 2,000 s, with the floor still
cooling at 4,000 s, as here (A5). `pca_needed` finds the warmest supply that reaches a target
in time: 17.5 °C reaches 26.7 °C in 30 minutes for that empty row.

**Gate snapshots** (C95): at chosen minutes the model's heat from the hot lining and floor
(scaled per seat) becomes the cabin's lining and floor heat sources, and the CFD runs steady
with the PCA's supply, so the Boussinesq solver never sees the 27 K swing at once. On the
narrow-body section the CFD's exhaust came within 0.25 K of the model's cabin air:

| Minute | Model's cabin air | CFD exhaust | CFD occupied zone | Energy balance |
| --- | --- | --- | --- | --- |
| 5 | 28.2 °C | 28.4 °C | 27.1 °C | +0.2 % |
| 30 | 24.8 °C | 25.0 °C | 24.1 °C | +0.1 % |

The occupied zone runs cooler than the mix: the heat comes off the crown.

**The aircraft in the terminal** (C96): in the demo terminal gate 1 is boarding a narrow-body
through a 20 m jet bridge, each a space joined at its doors. With PCA at 15 °C and 150
passengers aboard the cabin sits at 31 °C, short of capacity by 9 kW; with the PCA unit not
cooling (`pca-warm`) it reaches 39 °C and the bridge warms by 1.7 K.

### Buses and train cars

A bus (`kind: bus`) or train car (`kind: train_car`) is a cross-section along x like an aircraft
cabin, with near-vertical sides so its doors are openings on the footprint's long edges. The
city bus (`rooms/city-bus.yaml`) follows the Michigan bus [ZhangZ20bus]: 12.1 × 2.58 m, front
and rear doors on the kerb side, 70.8 m³/min through ceiling vent rows blowing down, one
1.22 × 0.46 m front return, 20 % fresh air; its 40 seats, aisle standing at 4 a square metre
[EN15663], glazing and sun are typical. The MRT car (`rooms/mrt-car.yaml`) is invented: 22.8 m,
four doors a side, benches between them, a standing crowd, ceiling slots at 15 °C, open
gangways (periodic ends). Each seat reports as in a cabin; a vehicle's checks are the seats'
operative temperature against the 24.6 °C neutral temperature for Singapore (21.5 + 0.11 ×
28 °C, ± 1.5 K) [Stuke14] and a main air speed under 0.5 m/s.

**At a stop**, steady, both doors open (`at-stop`, coarse, 23,000 cells, 3 minutes on 4
cores): the energy balance closed to +0.2 %. The doors exchanged 0.32 and 0.38 m³/s each way
against the buoyancy formula's 0.23 and 0.25, 41 and 52 % more, and 0.3 m³/s ran through the
bus, in at the front door and out at the rear, which the formula leaves out. The plan's 20 %
isn't met (To verify). The occupied air averaged 23.0 °C with the doors open.

**Along a route** (`simulation/route.py`): the car is one well-mixed air volume (its supply,
fresh-air share, people, lights, envelope and sun from the room file); at each stop the open
doors exchange air with the platform at the door formula's rate. A route file lists stops with
their dwell, platform air and run to the next. Air only, without the car's seats and panels,
so it swings faster than a real car would. The sample bus route (20 s at each 32 °C kerb, 2
minutes between [Ravindra20]) holds the bus near 23 °C while each stop's exchange brings the
CO₂ down from 1,800 ppm; on the sample MRT line the car leaves underground stations (25 °C
behind screen doors [MOT24]) at 23.7 °C and elevated ones (32 °C) at 25.3 to 25.4 °C.

**One stop in CFD** (`simulation.case.transient_doors` with both doors, 20 s open after 30 s
settling, then 120 s shut): 14.9 m³ came in, 10.0 through the front door and 5.0 through the
rear, against the per-cycle formula's 5.3 m³: 2.8 times, the vent jets again driving air in at
the front.

**Validation (B2 to B6) waits.** The bus, ICE, DLR train-lab and electric-bus papers report
their results mostly in figures or per-seat tables of aerosol and tracer; what they state in
text: the Michigan bus's geometry and air system (used above); the ICE car at 23.9 supply and
8.0 fresh-air changes an hour [Schmeling22]; the DLR train lab's 85 W manikins, 9.6 L/s a seat
at 14-16 °C and a contaminant removal efficiency of about 0.5 for all five inlet concepts
[Mommert26]; the electric bus's 20 s open and 2 min shut [Ravindra20], with no measured numbers.

### Cars

A car (`kind: car`, `rooms/small-car.yaml`) is a box with its **body** cut away: polygons in a
side view (x-z) or end view (y-z), extruded across, mark the dashboard, the space ahead of the
raked windscreen and behind the rear window, and the firewall as solid; their corners are grid
lines, so the face vents and the recirculation intake sit on their faces. Its dimensions and
glass are typical and invented (the car papers give neither); its air is the Nissan of
[Zhou19]: 0.12 m³/s at medium, recirculating, from face vents (the same authors give
0.072 m³/s for the same setting in 2020). Its scenarios hold the cabin at 24 °C by solving the
supply temperature, as a car's climate control does.

**Sun through the glass** (`simulation/solar.py`): each glazing panel has a solar
transmittance, and the sun's direct beam is traced through it on a grid of rays, through the
staircase of a raked windscreen, until it meets solid, a person or the domain's edge; the power
lands in the air beside the surface (the solver has no radiation, so the lit surface hands its
heat to the air at once) or in the person's cells. Parked with 900 W/m² from ahead at 60°,
381 W comes in: 147 W on the dashboard and floor, 108 W on each front occupant, 9 W on each
rear one. **Speed** sets the outside surface coefficient, 5.7 + 3.8 V W/m²K (V in m/s; to
verify), swapped for the 0.04 m²K/W outside film a U-value includes: 5.5 W/m²K glass becomes
3.0 parked and 5.6 at 50 km/h.

**Equivalent temperature** (`simulation/equivalent_temperature.py`) per body segment: each
segment is a virtual heated sensor at 200 W/m², Rolle's dummy's flux [Rolle22]; its surface
temperature follows from the segment's air, mean radiant temperature and speed, and its
equivalent temperature is the still, uniform surroundings in which it would lose the same flux
(so still uniform air is its own equivalent temperature). The calibration constants of ISO
14505-2 aren't needed and aren't used. Each segment's vote follows Rolle's regressions (83
subjects), with comfort zones at ±0.5 and ±1.5; the whole body is the segments' mean.

Parked in the sun on the fine mesh (6,000 cells, under 2 minutes on 2 cores), the climate
control's 18.6 °C supply mixes the cabin to 24.0 °C and the energy balance closes to +0.1 %.
The front occupants feel cool even with the sun on them: whole-body equivalent temperatures of
17.9 and 18.5 °C (votes about -1) and 14.2 to 14.6 °C at the thighs (votes -1.8,
uncomfortable), in the face vents' jets (up to 4.7 m/s); the rear ones sit at 20.2 and 20.6 °C
(votes -0.5 and -0.6). The car template's vent layout, not the method, is what that judges.

**Validation (B1) waits**: the Tianjin car papers [Zhou19, Zhou20] give no cabin dimensions,
glazing or vent geometry. What they state: 259.5 W/m² of sun on a parked driver's face, supply
settling near 10 °C after 40 minutes, head-to-calf differences from +13 to -6 K over two hours.

## The instant estimate

### Heat balance

In a well-mixed room, air leaves at room temperature, so the supply removes heat at a rate of
`ρ · cp · Q · (T_room - T_supply)`, where `ρ = 1.2 kg/m³`, `cp = 1006 J/kg·K` and `Q` is the
supply flow in m³/s. In steady state that equals the heat coming in: people, lights,
equipment, fan motors, the envelope `G · (T_out - T_room)`, and sun through the glass. Solving
for the room temperature gives:

```text
            ρ·cp·Q·T_supply + G·T_out + internal gains + solar
T_room  =  ---------------------------------------------------
                          ρ·cp·Q + G
```

The capacity to hold 26 °C is `ρ · cp · Q · (26 - T_supply)`. The spare capacity is that, minus
the heat that would come in at 26 °C. People give off 75 W of sensible heat each by default (ASHRAE,
seated office work); the scenario can change it.

An open door or side adds outside air: by buoyancy each opening exchanges
`Q = (C_d / 3) · W · √(g′H³)` each way, which grows with the square root of the room-to-outdoor
difference, so the estimate adds `ρ · cp · Q · (T_out - T_room)` and solves by iteration. The
gate holdroom's **boarding** scenario shows it: its aerobridge door brings in heat the closed room
doesn't have.

### Mean radiant temperature

People also exchange heat by radiation with the room's surfaces. The inside surface of an
external wall or window sits between the air and outdoors:

```text
T_surface = T_air + (U / h_i) × (T_out - T_air),   h_i = 7.7 W/m²K (ISO 6946)
```

Internal surfaces sit at the air temperature. The mean radiant temperature is the area-weighted
mean over the floor, ceiling and walls. Weighting by area instead of by view factor is a
simplification: it gives one value for the room rather than one per seat.

### Comfort at the mean condition

The estimate scores comfort (below) at the room temperature twice: in still air (0.1 m/s), and
near fans at a typical 0.8 m/s. Its verdict follows from those:

| Condition | Verdict |
| --- | --- |
| Room above 26 °C | Too warm: the supply can't hold 26 °C |
| PMV below -1 | Too cool: reduce the supply air |
| PMV -1 to -0.5 | Cool: the supply air could be reduced |
| PMV -0.5 to 0.5 | Comfortable |
| PMV 0.5 to 1 | Slightly warm |
| PMV above 1 | Too warm for comfort |

## Comfort: PMV by ISO 7730 and by ASHRAE 55

PMV (predicted mean vote, ISO 7730) predicts how a large group would rate the thermal
environment on a 7-point scale from -3 (cold) through 0 (neutral) to +3 (hot). It comes from a
heat balance of the human body using six inputs: air temperature, mean radiant temperature, air
speed, humidity, activity (met) and clothing (clo). PPD, the predicted percentage dissatisfied,
follows from PMV: 5% at PMV 0, about 26% at ±1. ISO 7730 sorts spaces into categories A, B and C
by PMV within ±0.2, ±0.5 and ±0.7; B is the usual office target, and ASHRAE 55 uses ±0.5. The
consultant's ±1 isn't a standard category; the demo shows it only for comparison.

The demo shows two versions:

- **PMV (ISO 7730)** at the local air speed. This is what most CFD comfort studies report. ISO
  7730 has no method for moving air, and its model holds only for 10 to 30 °C air, up to 1 m/s
  and PMV within ±2.
- **PMV (ASHRAE 55-2023, elevated air speed)** for air moving faster than 0.1 m/s. Plain PMV
  overstates how cold moving air feels. ASHRAE 55 instead works out the *cooling effect*: how
  many degrees cooler still air would have to be to feel the same, using the SET (standard
  effective temperature) model. It subtracts that from the air and radiant temperatures and
  scores PMV at 0.1 m/s; cells at or below 0.1 m/s are scored at their own speed. It holds up to
  2 m/s when occupants control the fans (0.8 m/s when they don't: `fans_controlled` in the
  scenario).

Cells outside a model's range aren't scored: the viewer hatches them, and the summary reports
the share out of range separately from the shares inside each category. Fan jets above 1 m/s,
for example, have no ISO 7730 score.

Air speed is converted to speed relative to the body first: `v + 0.3 × (met - 1)`. Both
calculations use [pythermalcomfort](https://pythermalcomfort.readthedocs.io/) 4.8.1; the ASHRAE
version is computed in-house with the same rule as its `pmv_ppd_ashrae`, which the tests use as
the reference. The cooling effect takes about 1 s per 20,000 cells, so for large rooms it is
tabulated once per run over air temperature, radiant temperature and speed and interpolated
(within 0.02 K). Just above 0.1 m/s pythermalcomfort's solver sometimes fails and returns 0; the
demo fills those cells in from 0 at 0.1 m/s and reports how many there were.

Offices default to 0.7 clo, typical of Singapore office wear [Schiavon et al. 2017]; the office
keeps the earlier 0.5 clo as the `light-clothing` scenario.

### Radiant temperature and the other comfort metrics

Each point has its own mean radiant temperature. The room's surfaces sit at the temperature of
the air beside them plus the heat they pass over the inside surface coefficient (7.7 W/m²K):
glazing and external walls warm with `U·(T_out - T_air)`, the floor, ceiling and walls with the
radiant gains they absorb, and the sunlit floor strip with the sun. A point sees each surface
in proportion to its solid angle (a small sphere's view; ISO 7726's angle factors for a person
are still to be checked against the standard), and `T_r⁴ = Σ F·T⁴`. Someone in the sun's beam
through the glazing also gets SolarCal's rise, `f_p·α·I / h_r` (projected area factor 0.25 and
absorptivity 0.67 to verify) [Arens et al. 2015].

The summary also reports, over the occupied zone: the ISO 7730 draught rate (from the local
turbulence, scored only between 20 and 26 °C and below 0.5 m/s, so not in fan jets), the seated
head-to-ankle temperature difference, the floor surfaces' temperatures and dissatisfied
shares, the vertical and horizontal radiant asymmetry at the nine monitor points (plane radiant
temperatures by projected solid angle), the operative temperature, SET on a sample of cells,
and ASHRAE 113's ADPI. Singapore's SS 553:2026 and SS 554:2026 limits aren't public; they'll be
added once the standards are bought.

## The CFD run

### The equations

The solver is OpenFOAM's `buoyantBoussinesqSimpleFoam`. It treats air as incompressible except
for buoyancy, where density falls in proportion to temperature (the Boussinesq approximation,
`β = 3.4 × 10⁻³ 1/K`). It solves for a steady state, with these equations in every cell:

- **Continuity:** what flows into a cell flows out.
- **Momentum:** the air's velocity responds to pressure, viscous and turbulent stresses, and
  buoyancy `g · β · (T - T_ref)`.
- **Energy:** temperature is carried by the flow, spread by turbulent mixing, and raised by heat
  sources.
- **Turbulence:** the RNG k-ε model, which suits mixed natural and forced convection indoors, with
  wall functions at surfaces. OpenFOAM's k-ε models leave out the turbulence that buoyancy
  produces or damps; the RNG model evaluated against room measurements included it [Zhang et
  al. 2007], so the case adds it back with `buoyancyTurbSource`. Realizable k-ε is an option
  (`turbulence: realizable` in a run request) for comparison.

SIMPLEC iterations update pressure, velocity, temperature and turbulence in turn until they stop
changing. Relaxation is low while the heat sources ramp up (pressure 0.3, velocity 0.3) and rises
after 300 iterations (pressure 0.7, velocity 0.5, with the momentum predictor on): heavy
relaxation throughout can make a run look converged when it isn't [Chen and Srebric 2002].
The solver stops at exactly 300 iterations, and again at 500 (where k and ε switch to second
order), and restarts with the new settings, so the same request always gives the same result.
Switching them whenever the run's watcher next looked made two runs of the sealed test box
differ by 0.2 K: buoyant plumes amplify a few iterations' difference.

### The mesh

The mesh is a structured grid of boxes over the room's bounding box, graded so cells are small
where the flow needs them [Srebric and Chen 2002]:

| Preset | At diffusers, grilles and fans | Occupied zone (to 2 m) | Above |
| --- | --- | --- | --- |
| Coarse | 15 cm | 25 cm | 35 cm |
| Medium | 10 cm | 20 cm | 30 cm |
| Fine | 6 cm | 12 cm | 20 cm |
| Facility (halls) | 25 cm | 50 cm | 2 m |

Along each axis, the target size is limited to grow by 1.2 per cell, and lines are placed so each
cell is as big as the target where it sits; lines fall exactly on the room's walls. A refined band
runs across the whole room (the grid is structured), so the office has about 43,000 cells on
coarse, 106,000 on medium and 406,000 on fine. Python decides which cells are air and which carry
sources, then OpenFOAM's tools turn that into the mesh:

1. `blockMesh` builds a grid with the same number of cells, numbered x fastest, then y, then z,
   and Python moves its points onto the graded lines, so Python knows every cell's number from
   its position.
2. Python picks the air cells (inside the footprint, outside obstacles) and the cells of every
   source zone, and writes them as cell sets. A source smaller than a cell grows to one cell, so
   none is lost.
3. `setsToZones` turns the sets into zones. `subsetMesh` keeps only the air cells; the faces
   that were next to removed cells become walls, so an L-shaped room or a table is cut out of the
   grid in steps of one cell.
4. `topoSet` picks the wall, floor and ceiling faces inside each diffuser's and grille's
   rectangle, and `createPatch` makes them inlet patches (`supply_<n>`) and outlet patches
   (`return_<n>`), one per diffuser and grille.

The grid's steps mean a slanted wall becomes a staircase, and anything smaller than a cell is
represented by one cell. k and ε start with upwind convection and switch to second order
(`limitedLinear`) after 500 iterations, once the flow has formed.

### Grid convergence and uncertainty

`python -m simulation.case.grid_study ROOM` runs a room on all three presets and reports the
grid convergence index of Celik et al. (2008): the representative cell size `h = (V / N)^(1/3)`
of each grid, the observed order of accuracy, the extrapolated value and `GCI_fine` for the mean
occupied temperature rise above the supply, the mean occupied speed, and temperature and speed
along two vertical lines. The tests check it against the paper's worked example.

The meeting room, measured on 2026-11-17 (7,888, 17,908 and 67,296 air cells; r = 1.31 and 1.56):

| Quantity | Coarse | Medium | Fine | Extrapolated | GCI fine |
| --- | --- | --- | --- | --- | --- |
| Mean occupied temperature rise above supply | 5.81 K | 6.06 K | 5.91 K | 5.76 K | 3.2% (oscillatory) |
| Mean occupied speed | 0.104 m/s | 0.114 m/s | 0.129 m/s | 0.24 m/s | 108% (order 0.28) |
| Energy balance | -2.5% | -1.7% | 0.0% | | |

The occupied temperature is grid-independent to about 3%; the slow occupied-zone speeds are not
yet, and still rise with each refinement, so speeds below about 0.15 m/s should be read as
uncertain on these grids. Point by point along the two vertical lines the profiles are far from
converged (mean GCI 70 to 230%, mostly oscillating), as expected for a plume that is averaged
rather than steady. The heat balance closes as the grid refines, which points to discretisation,
not a missing heat path, for the deficit in the validation table.

`python -m simulation.case.uncertainty ROOM --samples 8` samples the inputs that dominate indoor
CFD uncertainty [Chen and Gorle 2022]: each diffuser's flow ±20% (±30% with `--terminal`, from
measured terminal diffusers), heat gains ±10%, and outdoor temperature ±1 K, by Latin hypercube.
Each sample is an ordinary run; the report gives the spread of the occupied-zone results.

### Boundary conditions and sources

| Item | How it is modelled |
| --- | --- |
| Walls, floor, ceiling | No slip; no heat flux through them (envelope heat is a source, below) |
| Diffusers and grilles (momentum method) | `flowRateInletVelocity` over the gross face carries the exact flow; a `vectorSemiImplicitSource` in the first layer of cells in front adds the momentum the real jet has, `ΔM = ρQ[(Q/A_k)·d - (Q/A_face)·n]`, A_k the catalogue's effective area (typical values by kind when not given, with a warning) and d the discharge direction: four sides 3° below the ceiling for a 4-way diffuser, six spiralling sectors for a swirl diffuser, the vane angle for a grille [Srebric and Chen 2002] |
| Slots and long-throw nozzles (box method) | The velocity in a box in front of the opening is held at the jet's speed there, `V = K·Q / (x·√A_k)`, from the catalogue's throw [Nielsen 1992] |
| Supply temperature | Fixed at the scenario's supply temperature; no turbulent heat diffusion through the supply face, so the supply's heat is carried only by its flow |
| Returns | One patch per grille. With several, each takes a design share of the supply (`flow_m3_h`, or its face area) as `flowRateOutletVelocity`, and the largest stays at fixed pressure as the reference, so the ducts, not buoyancy, decide the split. Air leaves at whatever temperature reaches it |
| Supply turbulence | 5% intensity; mixing length 0.1 of the opening's hydraulic diameter (6 cm for a 600 mm square face) |
| People, lights, equipment, fan motors | The convective part of each source's heat spread over the cells of its box, `Q / (ρ · cp)` K·m³/s. The radiant part (people 70%, LED lights 50%, fluorescent 67%, recessed 59%, equipment with a fan 20% [ASHRAE RTS]; `radiant_fraction` or `subtype` override) goes to the cells along the floor, ceiling and walls, by area: with no radiation solve, surfaces pass it straight back to the air |
| External walls and glazing | A semi-implicit source in the cells beside each wall's opaque part and its glazing band, `Q = U·A·(T_out - T_air)`, so the heat through the wall falls as the air beside it warms |
| Sun | Heat on the floor strip the glazing projects onto along the sun (square on to the wall, at `sun_altitude_deg`, 30° by default), convected to the air from there |
| People as bodies (`model: bodies`) | Each person a block cut out of the mesh (seated 0.4 × 0.4 × 1.2 m, standing 0.4 × 0.3 × 1.7 m), at `layout` or in a regular pattern in the group's box; the convective heat goes into the layer of air cells around the blocks. A heated block gives the main flow around a person [Brohus and Nielsen 1996]. Bodies under two cells across fall back to a box, with a warning |
| Crowds (`model: crowd`) | `density_per_m2` over the box's floor area; heat spread from the floor to 1.2 m (seated) or 1.7 m (standing). With `crowd_drag`, a Darcy–Forchheimer drag on horizontal flow, `f = C_D·a`, C_D 1.1 and 0.6 m² frontal area per person: a plant-canopy analogy, not validated |
| Doors and open sides | See [doors and open sides](#doors-and-open-sides) |
| Fans | A fixed thrust (N, divided by ρ) on the disc's cells, in eight sectors so a swirl force turns about the axis; ceiling and HVLS fans have a blocked hub; one thrust per speed setting [Babich et al. 2022]. A bladeless fan is a solid body with an intake and a jet patch carrying its primary flow (the jet at the intake's mean temperature), plus the rest of its thrust in front of the jet; under two cells across, a disc with the same thrust. `fan_model: fixed_velocity` keeps the first plan's fixed-velocity disc for a room |

Fan thrust comes from a measured centreline speed: a round jet decays as `u_c = B·U0·D / x` with
`B ≈ 5.8`, so `T = ρ·(π/4)·(u_c·x / B)²` (`python -m simulation.fan_calibration SPEED DISTANCE`).
Without a measured thrust, a fan's thrust is the momentum of its rated flow through its disc,
`ρQ²/A`, which is what the first plan's fixed-velocity fans put in, and the run warns that it is
uncalibrated. Holding the velocity instead made downstream speed depend on how big the disc is
drawn (4.1 m/s at 1.2 m in the office on the graded grid) and doesn't conserve mass cell by cell.

Walls carry their heat into the air beside them as a source rather than through a wall boundary
condition: OpenFOAM's `externalWallHeatFluxTemperature` needs a conductivity field this solver
doesn't have, and a coded condition needs a compiler the image doesn't have. The source responds
to the air beside the wall the same way. The energy check counts each wall's actual gain, from
the solved air beside it.

### Doors and open sides

A room's `openings` are rectangles on its walls: doors (`door_hinged`, `door_sliding`), open
sides and transfer grilles, each `open` or `closed`; a scenario opens or closes them by name
(`door_states`), so the gate holdroom's **boarding** scenario opens its aerobridge door.

- **Doors (O2, the default)** open into a meshed buffer of outside air, 1.5 door heights deep
  (2 to 6 m), wider than the door and 1.5 door heights tall (at least 2 m above the door, at most
  the room), whose far and end sides are the boundary at outdoor pressure and temperature; its top
  is wall. With the top open too, the cells at the buffer's top corners, open on three faces,
  drew air in at 190 m/s within seven iterations beside the 8 m arrival hall's 3 m doors
  (PR 14). A boundary on the door plane itself dominated the error in a door-jet
  validation, and extending the domain fixed it [Singh 2025]. The wall beside the door, inside
  the buffer, is a baffle. Buffer cells are drawn in the 3D view but left out of every comfort
  statistic.
- **Open sides (O1)** are the boundary themselves, for wide openings where a buffer would be big.
- At either, `p_rgh` is held at the outdoor total pressure (outside air at rest), velocity follows
  the pressure, and air coming in is at the outdoor temperature, CO₂ and moisture. An opening
  onto another space can say what is beyond it instead (`outside_c`, `outside_co2_ppm`,
  `outside_pressure_pa`, the last above still outdoor air at the room's floor); a terminal
  drill-down sets them from the network.
- With any opening open, every return takes its design flow, so the room is balanced and the
  opening carries only what buoyancy drives; the opening is the pressure reference.
- **Air curtains** (`air_curtain`) hold the velocity in a strip of cells under the door head,
  down and tilted outward. They are scored by the share of the open door's exchange they stop,
  `E = 1 - Q / Q_open` [Frank and Linden 2014].

The flow through each door is measured on the door plane, and the heat it carries out of the
room counts in the energy check. The summary gives the exchange each way, the net flow, the
heat, the neutral plane (where the flow through the door turns from in to out), and the textbook
exchange for comparison:

```text
Q = (C_d / 3) · W · √(g′ H³),  g′ = g ΔT / T,  C_d ≈ 0.6      [Lane-Serff 1987; Linden 1999]
```

with ΔT between the air beside the door and outdoors. In a 4 × 3 m room with a 0.9 × 2 m door
and 30 °C outside, the CFD exchanged 547 m³/h each way against the formula's 481 m³/h (14 %
more), with the neutral plane at 1.04 m, and the energy balance closed to 0.0 % with the door
bringing in 0.7 kW (with the buffer's top open, before PR 14: 546 against 476 m³/h, 1.02 m). That is the OpenFOAM test in `tests/case/test_openfoam_openings.py` (within
20 %, neutral plane within 0.2 H of mid-height).

**Doors opening and closing (O3)** run transient (`buoyantBoussinesqPimpleFoam`,
`simulation/case/transient_doors.py`): the room is meshed twice with the same cells, the door
open (O2, with its buffer) and the door's faces as a wall, and the run goes in segments,
swapping the mesh each time the door opens or shuts and carrying every cell's values across.
The door opens and closes at once, like a fast sliding door, and passes nothing while shut. The
plan's porous zone switched in time was tried first and didn't block: a time-tabled momentum
sink drove the door cells to the speed limit, and a velocity constraint or a Darcy zone of
1e9 1/m² left the door passing what an open door passes. The exchange is measured row by row
up the door plane; summing |flow| face by face counted noise beside the door as flow. In the
test room (30 °C outside, 26.5 °C inside), 8 s openings let in 1.19 and 1.39 m³, about the
steady open-door rate times the open time (0.152 m³/s × 8 s = 1.2 m³) and 2.1 to 2.4 times
the per-cycle formula for a sliding door (0.57 m³, Kiel and Wilson's K with our 40 % sliding
reduction). Which is nearer a real door isn't known without measurements (To verify).

Air curtains are the weakest part. In the same room a 6 m/s curtain more than tripled the
exchange (E = -2.0): against a 2 K difference it is far too strong, splits at the floor and pumps
air both ways. A 1.5 m/s curtain cut the heat coming in by a third but not the volume, and that
run's energy balance was off by 13 %. Treat curtain results as indicative until one is checked
against measurements.

### Air quality

Three passive scalars ride on the solved flow [part 05]:

- **CO₂** from people (4.6 mL/s each seated, 6.2 standing [Persily and de Jonge 2017]), in ppm
  above outdoor air; the supply carries the recirculated share. A well-mixed room settles at
  outdoor + G / (f·Q), with f the scenario's outdoor-air share of the supply Q.
- **Age of air**, seconds since the air came in through a supply or an opening. The room's
  nominal time constant V/Q over the occupied zone's mean age is the air-change effectiveness
  (with doors open it counts only the supply, so it comes out high).
- **Moisture** from people (about 66 g/h each seated), in g/kg; local RH comes from it and the
  local temperature, with the scenario's RH as the occupied zone's mean. PMV uses the local RH.

The page maps all three; the summary gives their spread in the occupied zone and the exhaust's
CO₂. In a sealed room the exhaust's CO₂ matches outdoor + G/Q within 5 % (OpenFOAM test).

### Settling

Buoyant room flows rarely reach SIMPLE's residual targets: warm plumes wobble a little forever.
So the run watches what matters, every 10 iterations [Chen and Srebric 2002]:

- **energy:** the heat the supply removes, `ρ · cp · Q · (T_exhaust - T_supply)`, matches the
  heat put in within 1%;
- **mass:** the return flow matches the supply within 0.1%;
- **monitors:** the flow-weighted exhaust temperature and nine point monitors at seated head
  height (1.1 m) move by under 0.05 K, and their speeds by under 2% (or 0.01 m/s), over the last
  200 iterations.

A run that meets all three after at least 1,500 iterations has converged. Most rooms never meet
the third: plumes over people and lights keep oscillating. When the room's mean temperature has
stopped drifting (the two halves of the last 1,000 iterations agree within a quarter of the swing
and 0.1 K) but the monitors still oscillate, the run averages the temperature and velocity fields
over 1,500 more iterations and reports those means, with the oscillation's amplitude [Ramponi and
Blocken 2012]. An amplitude above 0.3 K or 20% of the local speed is flagged as unsteady: a
transient run would describe that room better. (Those two thresholds are our judgement, not
published values.)

A run that does neither stops at 5,000 (coarse), 6,000 (medium) or 8,000 (fine) iterations and
reports that it hit the limit. The summary records each criterion, the y+ of the wall faces (5th,
50th and 95th percentiles: wall functions assume y+ above about 30), and whether the result is
averaged.

Every `max(50, iterations ÷ 40)` iterations, an OpenFOAM `probes` function records the
temperature and velocity at the centre of every air cell in the viewer's slices, and a second one
records every air cell in the room (every n-th cell along each axis above 250,000 air cells,
`SIMULATION_VOLUME_FULL_LIMIT`) for the 3D replay. Each becomes `snapshots/<iteration>.vol.bin.gz`:
a JSON header with the grid lines, then T and the three velocity components as float16 arrays,
dense over the grid with NaN for solid cells (T stored as T - 25 °C, which keeps 15 to 35 °C to
within 0.004 K). The final result is written the same way at full resolution, `volume.bin.gz`.
The meeting room's 30 snapshot volumes and final volume take 2.1 MB. The run turns
each record into a snapshot, which is how the page plays the solve back. Probing only the slice
cells keeps this small: about 6,000 cells for the office on the coarse mesh.

Two things keep the first iterations stable while warm plumes start moving still air: low
under-relaxation for the first 300 iterations, and heat sources that ramp from zero to full over
those 300 iterations. Without the ramp, 12 kW of consoles in a thin layer of
cells diverged within 25 iterations.

The run is split across MPI ranks, at most one per 2,000 cells: below that, ranks spend more time
exchanging data than solving.

### Results

After the solve, Python reads the temperature and velocity in every air cell and:

1. cuts horizontal slices at 0.6, 1.2, 1.8 and 2.5 m, and a vertical section through the first
   supply diffuser, each on the mesh's own grid;
2. scores PMV by ISO 7730 and by ASHRAE 55 in every slice cell, with one mean radiant temperature
   for the room from the CFD's mean air temperature in the occupied zone, and marks cells outside
   each model's range;
3. writes `slices.json.gz` for the viewer and `summary.json`: minimum, mean and maximum air
   temperature, speed and PMV per height and over the occupied zone (0.1 to 1.8 m), the shares in
   ISO 7730 categories A, B and C and within ASHRAE's ±0.5 with the share out of range (none for
   2.5 m, above the occupied zone), the consultant's ±1, the share above 26 °C, the exhaust
   temperature and the energy balance.

## Checking a run

Every run checks itself. All heat enters as known sources and leaves only in the exhaust air, so
the heat the supply removes must equal the heat put in. A run within about 5% has carried heat
correctly; a bigger error means it stopped before the temperature field had settled.

### Validation

Every library room on the coarse mesh, and the office on the medium mesh, with the default
scenario. Measured on 2026-11-17 on an Apple M-series laptop with 10 cores for Docker, one run at a
time; the laptop was also running other work, so times are upper bounds.

| Room | Air cells | Ranks | Iterations | Time | Exhaust | Estimate | Energy balance | Mass balance | Result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Meeting room | 4,440 | 2 | 4,612 | 36 s | 22.9 °C | 23.0 °C | -1.1% | -0.006% | averaged (±0.29 K) |
| Office, Level 6 Room 1 | 17,832 | 8 | 3,573 | 1.7 min | 22.1 °C | 22.3 °C | -2.6% | 0.000% | averaged (±0.34 K) |
| L-shaped lounge | 22,528 | 10 | 3,521 | 3.7 min | 21.7 °C | 22.1 °C | -5.2% | -0.008% | averaged (±3.26 K) |
| Control room | 36,768 | 10 | 3,556 | 5.7 min | 21.3 °C | 21.5 °C | -2.8% | -0.001% | averaged (±1.85 K) |
| Gate holdroom | 129,264 | 10 | 3,757 | 14.3 min | 21.8 °C | 21.9 °C | -1.2% | -0.002% | averaged (±0.75 K) |
| Office, Level 7 east wing | 32,940 | 10 | 3,887 | 5.8 min | 24.3 °C | 24.3 °C | -0.7% | +0.007% | averaged (±1.78 K) |
| Office, medium mesh | 83,840 | 10 | 4,334 | 12.9 min | 22.1 °C | 22.3 °C | -3.0% | +0.006% | averaged (±0.28 K) |

Every room oscillated without drifting, so every result is averaged over 1,500 iterations; ± is
the oscillation's amplitude at the worst monitor point (plumes over people and in the fan jets).
Mass balances to within 0.01% everywhere. The heat balance is within 1% only for the Level 7
office; the others lose 1 to 5% of the heat they're given, most where fans are held at a fixed
velocity (that holds the flow but doesn't conserve mass cell by cell, which the next change to
fans removes) and in the L-shaped lounge, whose plumes swing by over 3 K. Every exhaust
temperature is within 0.4 K of the heat balance's estimate.

The coarse and medium office runs agree on what matters for comfort: mean occupied air
22.6 °C against 22.3 °C, and mean ASHRAE PMV -0.74 against -0.80. They differ in the fan jets,
where the medium mesh's smaller fan discs blow faster (3.4 m/s against 2.6 m/s at 1.2 m).

A sealed 2 × 2 × 2.5 m box with 500 W and 180 m³/h of 15 °C air must exhaust at
`15 + 500 / (1.2 × 1006 × 0.05) = 23.3 °C`. That is the OpenFOAM test in `tests/case/`.

### Benchmarks with measured data

`python -m simulation.validation CASE --mesh MESH --turbulence MODEL` runs a benchmark room and
compares its final 3D result with the measurements along each measured line (trilinear
interpolation between cell centres). Results, with a plot per run, are in `validation/results/`.
The `validation` pytest marker runs them; ordinary `pytest` skips them.

**V2, IEA Annex 20 2D** [Nielsen90]: an isothermal wall jet from a 0.168 m slot under the ceiling
of a 9 × 3 × 3 m room, laser-Doppler velocities on four lines (Aalborg University's data). Our
working bar is 0.1 u0 RMS on every line, until the published RANS errors in [Zhang07] are read off
its figures. Measured on 2026-11-17:

| Mesh | Air cells | Model | x = H | x = 2H | jet, h/2 below ceiling | floor, h/2 above it | Worst |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Medium | 32,340 | RNG k-ε | 0.109 | 0.046 | 0.180 | 0.086 | 0.180 |
| Medium | 32,340 | realizable k-ε | 0.105 | 0.070 | 0.163 | 0.114 | 0.163 |
| Fine | 134,300 | RNG k-ε | 0.104 | 0.060 | 0.066 | 0.101 | 0.104 |
| Fine | 134,300 | realizable k-ε | 0.131 | 0.062 | 0.074 | 0.125 | 0.131 |

RMS errors in u/u0. On the fine mesh the jet's decay along the ceiling and the profile at 2H
match the measurements closely; both k-ε models under-predict the return flow along the floor
(the known weakness of k-ε here), which keeps the worst line just over the bar. On the fine mesh
RNG is closer on every line, so it stays the default (C58); on the medium mesh realizable is a
little closer along the jet. V3–V5, V7 and V12 still have to be digitised before the choice rests
on more than one case. The medium mesh puts only two cells across the slot, and the jet decays too
fast there.

V10 (the Chengdu terminal [Liu09]) isn't built: the paper gives the hall's height and length,
the 130 nozzles' height and angle, winter surface temperatures and one measured profile (19.5 °C
at 0.5 m to 24.5 °C at 10 m), but not the hall's width, the supply flow or temperature, or the
loads, and its table of measurements is an image. A benchmark built on invented inputs would
test nothing, so it waits for a terminal dataset with its boundary conditions.

V2 found a fault that affected every room: a wall grille flush with the ceiling also took the
first row of ceiling faces as part of its patch, so part of its air blew straight down. Before
the fix, the fine mesh's worst error was 0.28 and the jet fell to 0.2 u0 a metre from the slot.

### Against the consultant's study

The office room reproduces the study this demo is based on: one 2,780 m³/h diffuser at 15 °C,
four bladeless fans, 24 people and 829 W of lights, with 33 °C outdoors. The study doesn't give
the room's size, the walls, the sun or the fans' thrust, so the demo assumes a 12 × 8 × 3 m room,
one west-facing wall with 40% glazing and 3.5 kW of afternoon sun, and 0.7 clo. The fans' thrust
(0.074 N each) is calibrated to the study's own 1.08 m/s peak at 1.2 m, so the speed row below
checks the jet model rather than predicting the study.

| | Study | Demo (graded coarse mesh, 2026-11-17) |
| --- | --- | --- |
| Room below 26 °C | yes | yes: occupied zone mean 22.8 °C |
| Highest speed at 1.2 m | 1.08 m/s | 1.27 m/s |
| Lowest PMV at 1.2 m | about -0.99 | -1.7 by ISO 7730 and -1.9 by ASHRAE 55 |
| Supply could be reduced | yes | yes: the estimate shows 3.6 kW spare and PMV -0.5 in still air |

With fixed-thrust fans the jets now match the study's speeds (they were 2.6 m/s with the first
plan's fixed-velocity fans), and the heat balance closes to -0.6%. The room is still cooler than
the study's, so its lowest PMV is lower: the study's heat gains and surfaces aren't published,
and this demo still puts every source's heat straight into the air.

## Design answers

The consultant's real deliverable is a decision, "the supply could be reduced", so the tool
answers design questions directly (part 09).

**Traffic lights.** Every run gets a check per zone, diffuser, fan and opening, and one on the
run itself, green, amber or red with the reason in words. They're listed under the results and
colour the diffusers and fans in the 3D view.

| Object | Green | Amber | Red |
| --- | --- | --- | --- |
| Occupied zone | Mean below 26 °C and at least 90 % of valid cells within ASHRAE PMV ±0.5 | 80–90 % | Below 80 %, or above 26 °C |
| Diffuser | Draught rate under 20 % in the occupied cells within 1.5 m | 20–30 % | Over 30 %, or dumping |
| Fan | Within ASHRAE 55's speed limit where people sit | Over 0.8 m/s without occupant control | No comfort model valid there |
| Opening | The heat it brings in is within the spare capacity | — | It exceeds the spare capacity |
| Run | Converged, energy within 1 % | Averaged (oscillating), or energy 1–5 % | Not converged, or energy over 5 % |

"Dumping", a cold jet falling into the occupied zone, is our own rule: over 10 % of the occupied
cells under a diffuser at least 2 K colder than the occupied mean and moving faster than 0.3 m/s.

**A target room temperature.** A scenario can give `target_room_c` instead of a supply
temperature. At the target the well-mixed heat balance is linear in the supply temperature, so
the estimate solves for it (holding the flow), every diffuser moves by the same amount, and the
CFD reports the occupied mean it actually got. The office needs 16.8 °C supply for 24 °C and
19.4 °C for 26.5 °C.

**Several runs at once** (`python -m simulation.sweep`, results in `runs/sweeps/` and on the
page):

- `run SWEEP.yaml`: one or two scenario inputs, every combination an ordinary run. A room file's
  `matrix:` does the same as named scenarios, for **Run all scenarios**.
- `minimum ROOM`: the lowest supply flow that still passes, which we define as occupied mean at
  or below 26 °C, mean ASHRAE PMV at or below +0.5, and no diffuser or fan red. The estimate
  gives the flow at which the mixed room reaches 26 °C; CFD then bisects between that and the
  scenario's flow, at most five runs. The fan energy saved is `1 - (Q_min / Q)³` for a fixed duct
  system.
- `fan-first ROOM`: 24 °C with the fans off against 26.5 °C with them on, each with its supply
  temperature solved for the target; in a Singapore office this saved 32 % of cooling energy
  with no loss of satisfaction [Kent et al. 2023]. It reports the cooling each needs, the fans'
  power and the difference in SET.
- **Run with and without fans** on the page queues the same scenario with every fan on and off.

The office's fan-first pair (coarse mesh, 2026-11-17) hit both targets: 23.7 °C with the fans
off (supply solved at 16.9 °C) and 26.6 °C with them on (19.4 °C). The sensible cooling was
almost the same, 6.7 kW against 6.5 kW: the heat to remove doesn't change much, and the saving
a fan-first design gets comes from the chiller making warmer water, which the tool doesn't
model. Averaged over the occupied zone, the four small fans didn't make up for 2.9 K: SET rose
2.9 K and mean PMV from -0.14 to +0.63. Their jets cover little of the room; near them the
cooling effect is there (draught and PMV maps), but this office would need more or bigger fans
to run at 26.5 °C.

**The report.** **Open the report** under a run's results gives one printable page laid out like
the consultant's: the question and the answer, the inputs with the assumptions written as
comments in the room file, the method (solver, turbulence model, mesh, convergence, energy
balance, y+, validation), maps of temperature, speed and PMV at 0.6, 1.2 and 1.8 m and in the
section, the local discomfort metrics, the checks and a conclusion. Print it to PDF from the
browser.

### Sensors and calibration

`simulation/calibration.py` reads logger CSVs (time, x, y, z, T and optionally sensor, RH,
speed), averages each sensor, and compares it with the run's air at that point (the cell holding
it, or the nearest air cell). It tunes a few scenario inputs to the sensors by Gauss-Newton:
each step runs CFD once per input with the input nudged, for the slopes, then once at the new
values, within each input's bounds. The result is a scenario line for the room file, commented
with the dataset and date. Inputs that act alike (a warmer supply and more gains both warm the
whole room) fit the sensors without being told apart: tune one of them.

No real room's sensor data exists yet. As a stand-in, a meeting-room run at a 17 °C supply was
the "room": five sensors read off it, with 0.1 K of noise added. Starting from the room file's
16 °C, calibration found 17.03 °C after two Gauss-Newton steps and five runs (about an hour on
coarse, two cores), the error at the sensors falling from 1.03 K to 0.08 K, below the noise.

### Surrogate

`simulation/surrogate.py` takes a room's finished runs on one mesh (a sweep) and keeps the main
patterns of their temperature fields (POD: the SVD of the stacked fields, to 99.9 % of the
variance); radial basis functions interpolate each pattern's weight over the inputs that vary.
A prediction is the mean plus the weighted patterns. Nine meeting-room runs (supply 14, 16 and
18 °C by 400, 600 and 800 m³/h, coarse) gave three patterns. Predicting each run from the
other eight, the error over the air was 0.26 to 0.66 K RMS and the occupied mean was off by
0.18 to 0.54 K (median 0.40 K), largest at the edge of the range; a prediction takes 0.1 ms
against about 12 minutes for the run. Once a room has a surrogate, the instant estimate shows
it with that error, and says to run CFD when the inputs leave its runs' range. The 3D neural
operator (C74) waits for a few hundred runs of a room and the BEAR-CFD benchmark.

## Performance

Measured on the laptop (Apple silicon, 10 cores, Docker with 8 GB), part 12. Every run's
summary now has `resources`: seconds and peak memory per stage, seconds per iteration.

**Where the time goes.** Solving is over 95 % of every run: meshing took at most 20 s (the
509,000-cell office floor) and scoring comfort at most 30 s, against minutes to an hour of
solving. So a mesh cache, binary field files and faster post-processing would save little,
and weren't built; the solve is where the gains are.

**Ranks.** The office on the coarse mesh (43,000 cells), the same run on 1 to 8 ranks:

| Ranks | Seconds per iteration | Run | Peak memory while solving |
| --- | --- | --- | --- |
| 1 | 0.160 | 812 s | 470 MB |
| 2 | 0.090 | 394 s | 585 MB |
| 4 | 0.051 | 269 s | 782 MB |
| 8 | 0.069 | 309 s | 1,200 MB |

Four ranks were fastest, about 11,000 cells each; eight spent more time talking than solving.
A run now takes one rank per 10,000 cells (it was one per 2,000, which put the office on all
10 cores at 25 to 30 µs of core time per cell and iteration, against 13.5 on 4). The page's
queue runs several runs side by side when their ranks fit in the cores, in order.

**Memory.** Each rank adds about 110 MB on top of about 360 MB for the run itself (the table
above). Each cell adds about 3.8 kB: the data hall (205,542 cells, 4 ranks) peaked at 1,400 MB
against the office's 782 MB, so 4 kB is used, twice the 1 to 2 GB per million cells often
quoted for plain RANS (buoyancy, three scalars, averaged fields and the sources add to it).
Before meshing, a run's peak is estimated from its cells and ranks and refused, with the
numbers, if it is over 80 % of the memory the container has: on the laptop's 8 GB that is
about 1.4 M cells on 4 ranks. A run killed by the kernel
says "Ran out of memory while …" with its peak, instead of a bare signal 9.

**Warm starts.** A scenario change on the same mesh can start from a finished run's fields
(`simulate ROOM --warm-start RUN_ID`; sweeps chain them automatically). The run starts at
iteration 1,700, past the ramps, and is checked by a mesh signature (grid, air cells, patch
sizes): a different mesh starts cold and the summary says why. The office's `peak` scenario:

| Start | Iterations | Solve | Occupied mean | Energy balance |
| --- | --- | --- | --- | --- |
| Cold | 4,080 | 306 s | 22.94 °C | +0.9 % |
| Warm, from the default scenario | 3,105 | 235 s | 23.00 °C | -0.4 % |

1.3 times faster, with the result 0.06 K apart. Not the 2 to 5 times hoped for: this room's
flow oscillates, so the run still waits until the drift from the new scenario has gone (about
1,600 iterations here) and then averages over a fixed 1,500. A room that settles gains more.

**Not done here.** A single-precision OpenFOAM build, Graviton compiler flags, GAMG tuning per
room, a GPU linear solver and a fast preview solver need a custom OpenFOAM build or cloud
hardware, and are left as evaluations (progress.md).

## What the model leaves out

- **Steady state only.** No pull-down after start-up, and no changes over a day.
- **No radiation in the solve.** Sun is a heat source in the air by the glazing, not light
  landing on the floor; the mean radiant temperature is one value per room.
- **Simplified devices.** Diffusers and fans are momentum sources calibrated to catalogue areas
  and measured speeds, not resolved geometry; people are heat spread over a box or heated
  blocks, not human shapes, and lights are heat spread over a box. Ceiling 4-way diffusers
  throw too far: about twice the catalogue throw for the Titus TMS (throw test above).
- **Grid geometry.** Shapes follow the grid, in steps of one cell. Obstacles and slabs aren't
  radiant surfaces: the mean radiant temperature sees the room's walls, floor and ceiling.
- **Ducts are steady and fixed.** The duct split is solved once from the room's design, not
  coupled to the pressure in the room, and fitting K are typical values unless the file says.
- **Moisture is passive.** It is carried with the air from people and open doors, but there is
  no condensation and no latent load on the coil.
- **Doors are steady.** A door held open, not opening and closing; people walking through aren't
  modelled.
- **Not calibrated against sensors.** The results show how a design behaves, not a measured room.
