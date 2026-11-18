# 8. The whole terminal

A terminal is roughly 0.5 to 1 km long over several levels, made of dozens of separately
conditioned spaces joined by doors and open sides: departure hall, check-in, security, piers, gate
holdrooms, retail, baggage reclaim, arrival hall. One CFD mesh over all of it at comfort resolution
is 50 to 200 M cells, which takes multi-node HPC and hours to days per scenario.

So the terminal is simulated at three levels, all from one terminal file:

| Level | What runs | Time per scenario | Use |
| --- | --- | --- | --- |
| A. Network | Every space as one or two well-mixed zones, joined by openings | Under a second | What-if as you type; finds the problem spaces |
| B. Drill-down | CFD of one space or a group, boundaries from the network | Minutes to 2 hours | Detail where it matters |
| C. Whole-terminal CFD | One CFD run over the entire terminal, on a cluster | Hours to a day or two | The full picture and a final design check |

This is the approach of [TAK23] (a cheap model where the flow is simple, CFD where it isn't,
exchanging boundary values), of coupled multizone–CFD [WangChen07, Wang10], and of commercial
practice: IES VE MicroFlo and DesignBuilder take a CFD snapshot's boundary conditions from the
energy model's airflow network, and consultants study airports with a network or energy model plus
targeted CFD [IND]. Level C is what the user asked for on top: the whole building at once.

**Why this changes:** C45 to C48, C77 and C96 in the [README](README.md#changes-and-the-findings-behind-them).

## Terminal file

```yaml
# yaml-language-server: $schema=terminal.schema.json
id: demo-terminal
name: Demo terminal
outdoor_c: 33
spaces:
  - {id: departure-hall, room: departure-hall.yaml, origin: [0, 0, 0]}
  - {id: check-in,       room: check-in.yaml,       origin: [150, 0, 0]}
  - {id: pier-a,         room: pier.yaml,           origin: [0, 60, 0]}
connections:                 # pair openings already defined in each room file (part 05)
  - {from: departure-hall.Check-in opening, to: check-in.Hall opening}
  - {from: departure-hall.Main door, to: outdoors, state: {open_fraction: 0.3}}
systems:
  - {id: ahu-1, supply_c: 15, serves: [departure-hall, check-in]}
```

**Openings are defined once, in the room files** (`openings` in [05](05-people-and-openings.md):
geometry, kind, default state). The terminal file only **pairs** them (`room-id.opening-name`, or
`outdoors`) and may override their `state` per terminal scenario. Two paired openings must have
the same size within 5 cm; the loader checks it. A room opened alone (outside a terminal) treats
`connects_to` as written in its own file.

## Level A: network solve

`simulation/terminal_network.py` (new):

1. Each space is one well-mixed zone, or two (occupied and roof) for halls over 6 m, extending
   `energy_balance.py`.
2. Flow through each opening from the pressure difference across it, with stack and buoyancy
   terms: bidirectional exchange Q = (C_d/3)·W·√(g′H³) for large openings, Q = C_d·A·√(2Δp/ρ) for
   small ones, C_d ≈ 0.6 [LaneSerff87, KielWilson89] (the CONTAM approach [WangChen07]).
3. Solve heat and mass balances together (Newton); per space output: temperature (and roof
   temperature), cooling load, spare capacity, PMV in still air and at fans, CO₂, air in and out
   per opening.
4. Under a second for about 50 spaces.
5. Where a space has a drill-down run, its CFD age of air and ventilation effectiveness replace the
   well-mixed assumption: air-change rates from CFD differed 75–150 % from perfect mixing
   [Korhonen22]. Surface convection rises with fan speed (median 47 % at top speed [Solmaz26]), so
   spaces with fans use fan-dependent surface coefficients (C77).

**Terminal view** on the page: a plan coloured by temperature, PMV or spare capacity, updated as
you type; spaces flagged too warm, over-cooled or short of capacity (the traffic light of [09](09-design-tools.md)).

## Level B: drill-down CFD

1. Click a space (or a group of neighbours, up to the `facility` cell budget) to run CFD on it.
2. Each opening to a neighbour becomes an O1 opening ([05](05-people-and-openings.md)) whose outside
   state (temperature, CO₂, pressure) comes from the network. Wang & Chen found exchanging
   pressure is the most stable coupling [WangChen07].
3. When the run finishes, its exhaust temperature, occupied/roof split and opening flows replace
   the network's values for that space, and the network solves again, so neighbours see it.
4. Iterate (network ↔ CFD) until opening flows change by less than 5 %; usually 2 to 3 passes.
5. Each drill-down is an ordinary run with the six-step replay ([11](11-replay.md)); **Room and
   loads** shows each opening's inflow and where it came from.

## Level C: whole-terminal CFD

- **Mesh.** Graded structured grids per space ([02](02-mesh-and-solver.md)), joined at openings: about
  0.5 m in occupied zones, 1.5–3 m in roof spaces, finer at devices; 50–200 M cells. Fallback for
  this level only: `snappyHexMesh` on the terminal geometry (decision 1).
- **Compute.** AWS ParallelCluster with `hpc7g.16xlarge` nodes (64 cores, EFA), started per run and
  torn down after; about one core per 50–100 k cells, so 8 to 30 nodes (decision 10). Versioned
  solver image per release, so old runs stay reproducible (as Big Ass Fans' OpenFOAM service does
  [IND]). Show estimated cost and time before starting; ask to confirm.
- **Starting point.** Network temperatures per space, plus any drill-down fields mapped in.
- **Long runs.** Restart files every two hours; resume after a node failure (on-demand nodes; `hpc7g` is likely not offered as Spot);
  progress per stage in the queue.
- **Results.** Comfort post-processing in parallel on the cluster; slices stored as tiles per
  space and level; the page loads what is on screen.
- **Replay.** Same six steps; **Solve** probes a capped, downsampled set across the terminal;
  full detail at **Comfort** ([11](11-replay.md)).
- **Check.** Each space's CFD result against the network and any drill-down; a large gap points to
  an opening the network got wrong and recalibrates level A.

## Storeys

A terminal stands on several floors. A space's `origin` z is its floor; spaces stand over one
another with a floor of at least 0.2 m between them, and must not overlap (the loader checks
both). Floors connect through a space that runs through them (an escalator hall or atrium), at
wall openings at each floor's height; floor openings between two stacked spaces are not modelled
(a well is a space). The network needs nothing new: zones and openings are already at absolute
heights. The whole-terminal case cuts the plan into rectangles at every outline corner
(`terminal_levels.py`): each is solid where no space stands, each wall between two spaces is a
partition over the heights both have (`Partition.z_m`), and an outline edge with several spaces
over it takes all their walls by area. Stacked spaces' outlines run along x and y. Terminal view
shows a floor at a time.

## Library

One invented terminal of about 12 spaces from the facility rooms in [07](07-facilities.md). A real
terminal needs its drawings and design loads (DXF import, [07](07-facilities.md)).

## Tests

- `test_terminal_network.py`: two spaces and a door against the exchange formula; stack effect in
  a tall space; total load equals the sum of spaces; 50 spaces solve in under a second.
- Drill-down of the departure hall with network boundaries agrees with the network's hall
  temperature within 1 K after coupling.
- Level C: the library terminal runs end to end on the cluster, energy balance within 1 %, replays in
  six steps, and the page shows the whole terminal and any space at full resolution.
