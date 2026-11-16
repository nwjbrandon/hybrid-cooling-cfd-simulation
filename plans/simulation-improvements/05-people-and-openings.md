# 5. People and openings

Today people are a box of volumetric heat (75 W each), with no body, no blockage, no CO₂ and no
moisture, and every room is sealed except for its diffusers and returns. This part adds people at
several levels of detail, air quality from people, and openings: doors and open sides to
outdoors or a neighbouring space, steady and opening and closing.

**Why this changes:** C21 to C28, C70 and C78 in the [README](README.md#changes-and-the-findings-behind-them).

## People: levels of detail

| Level | Model | Grid | Good for | OpenFOAM |
| --- | --- | --- | --- | --- |
| P0 (today) | Group box, all heat in the air | 10–25 cm | Room heat balance | `scalarSemiImplicitSource` on a cellZone |
| P1 (new default) | Group box, convective share only in the air; radiant share on room surfaces ([03](03-heat-and-envelope.md)) | 10–25 cm | Room temperature and speed [Brohus96] | Same, plus surface flux |
| P2 | Each person a heated block cut out of the mesh: seated 0.4 × 0.4 × 1.2 m, standing 0.4 × 0.3 × 1.7 m; convective heat as surface flux | ≤ 5 cm near bodies (graded grid) | Local comfort, blockage, plumes | `subsetMesh` removes cells; `topoSet` + `createPatch` per body; `fixedGradient` T from flux |
| P3 | Human-shaped manikin (STL) with prism layers | ~1 cm, or y+ ≈ 1 | Breathing-zone exposure | `snappyHexMesh`; out of scope here, noted for exposure studies |
| Crowd | Distributed source per m² over 0–1.7 m, optional drag | 25 cm–1 m | Airport queues, holdrooms | Source per zone; `explicitPorositySource` (Darcy–Forchheimer, f ≈ C_D·a with C_D 1–1.2 and 0.5–0.7 m² frontal area per person) where jets cross a crowd |

Even a heated box predicts the main flow features around a person [Brohus96]; better geometry
mainly helps near the body [GaoNiu05]. Recent work agrees: manikin shape changed results only near
the body, and mesh type by under 1 % elsewhere [Zasimova23]; a porous volumetric heat source
reproduced a measured plume at about 70 % less cost than a detailed source [Mateus24] (C78). The crowd porosity is an analogy with plant-canopy models;
no validated crowd-porosity paper was found, so it is optional and flagged as such.

`PeopleGroup` in `room.py` gains `model` (`box`, `bodies`, `crowd`), `posture` (`seated`,
`standing`), `density_per_m2` (for `crowd`, instead of `count`), and per-person `layout` when
`bodies` (generated as a regular pattern inside the box if not given).

**Defaults per person** (configurable per group):

| Quantity | Seated office | Standing / walking | Source |
| --- | --- | --- | --- |
| Sensible heat | 70–75 W | 75 W | ASHRAE Fundamentals ch. 18 (via [ASHRAE-RTS]) |
| Convective / radiant | 30–40 / 60–70 | same | [ASHRAE-RTS, Brohus96, Srebric07] |
| CO₂ | 0.0046 L/s (1.2 met) | 0.0053–0.0076 L/s (1.4–2.0 met) | [Persily17] |
| Moisture (latent) | ~45 W → 66 g/h | 55–70 W → 80–100 g/h | ASHRAE Fundamentals ch. 18 |
| Plume above a standing person | ~125–153 m³/h | — | [Sankaran24] (validation) |

**Moving people.** Not modelled in steady runs: the disturbance from a walker recovers quickly
[Shih07]. Walking matters for local exposure at doors and gates [Saarinen15, Zheng23], which needs
overset meshes and millisecond time steps, so it is out of scope.

## Air quality from people

Two `scalarTransport` function objects in every run, nearly free:

| Scalar | Source | Boundaries | Output |
| --- | --- | --- | --- |
| CO₂ (ppm above outdoor) | Per person zone, rate × people, as above | Supply: outdoor-air share × 0 + recirculated share (from the estimate); returns `inletOutlet` | Map at 1.1/1.7 m breathing height; mean and max in occupied zone |
| Age of air (s) | Uniform 1 s/s | Supply 0; returns `inletOutlet` | Local mean age; air-change effectiveness |

Moisture as a third scalar (g/kg) feeds local RH into PMV in [06](06-comfort.md) instead of one RH
per room.

## Openings

`Room` gains `openings`: a rectangle on a wall (or an open side), `connects_to` (`outdoors` or
another space in a terminal file, [08](08-terminal.md)), `state` (`open`, `closed`, or a cycle),
and `kind` (`door_hinged`, `door_sliding`, `open_side`, `transfer_grille`), optional `air_curtain`.

| Level | Model | Use | OpenFOAM |
| --- | --- | --- | --- |
| O1 | Opening patch to a fixed outside state | Concourses with open ends, doors held open | p_rgh `prghTotalPressure` (or `prghPressure`, p = 0 at hRef); U `pressureInletOutletVelocity`; T, k, ε, scalars `inletOutlet` with outdoor values [OF-prgh] |
| O2 | Extended outdoor domain several door heights deep (1–2 building heights for a façade), far-field `prghTotalPressure` | When the neutral plane through a big opening matters | Grid extended outside the footprint; cells marked outdoor |
| O3 | Door opening and closing (transient) | Air let in per cycle | `buoyantBoussinesqPimpleFoam`; door as a cellZone switched blocked/open in time (porosity) for sliding doors; moving mesh only for hinged doors (out of scope) |
| Curtain | Slot jet with paired recirculation intake | Entrances with air curtains | `fixedValue` U at the jet angle + `flowRateOutletVelocity` intake; score by effectiveness E [FrankLinden14] |

**Doors default to O2** (C70): a door is an opening into a meshed buffer volume (the corridor,
the next room, or outdoor air a few door heights deep), not a boundary on the door plane. In a
recent door-jet validation the door-plane boundary dominated the error and extending the domain
fixed the jet decay, while the turbulence model made little difference [Singh25]. O1 stays for
wide open sides (concourse ends) where a buffer would be very large. Door and window state also
dominated stratification and local discomfort in a full-scale house [Fatahian26]. Repeated swing-door
openings leave a lasting wake that a steady run can't capture [Chahardoli25], hence the per-cycle
formulas below for O1/O2 runs and O3 for real transients.

Steady Boussinesq runs with openings converge poorly; initialise p_rgh hydrostatically, and run
O1 pseudo-transient (PIMPLE, large time step) until time-averaged values settle if SIMPLE stalls.

**Checks against formulas** (used in tests and shown on the page):

- Buoyancy exchange through an open door: Q = (C_d / 3)·W·√(g′H³), g′ = gΔT/T, C_d ≈ 0.6,
  neutral plane near mid-height [LaneSerff87, Linden99]. Measured outflow coefficient 0.73
  [Steckler82].
- Pressure-driven: Q = C_d·A·√(2Δp/ρ).
- Per door cycle: V = (K/3)·W·√(gH³ΔT/T)·t_open, K = 0.4 + 0.0045·ΔT full scale; hinged doors also
  pump ~50 % of their swept volume (π/4)·H·W² [KielWilson89]. Sliding doors let through 36–79 %
  less than hinged [Tang13, Kalliomaki].
- Stack pressure over a tall hall: Δp ≈ ρgh·ΔT/T (about 5.6 Pa over 18 m at ΔT = 8 K).

The estimate in `energy_balance.py` adds infiltration through openings from these formulas, so the
instant estimate and the CFD agree on the extra load.

## The change

| File | Change |
| --- | --- |
| `simulation/room.py` | People `model`, `posture`, `density_per_m2`, `layout`; `openings` |
| `simulation/loads.py` | Per-person CO₂ and moisture; infiltration per opening |
| `simulation/energy_balance.py` | Infiltration load; CO₂ steady state for the estimate |
| `case/select_cells.py` | Body cells removed (P2); crowd zones; opening faces; outdoor cells (O2) |
| `case/write_case.py` | Body patches; opening BCs; `scalarTransport` CO₂, age, moisture; porosity; curtain patches; PIMPLE case for O3 |
| `case/run_simulation.py` | Transient runs: time-averaging window, cycle count |
| `case/summarise_results.py` | CO₂, age, RH maps; flow in/out per opening; neutral plane height |

## Tests

- `test_select_cells.py`: bodies removed, patches per body, crowd zone volumes.
- `test_energy_balance.py`: door exchange against the formula; stack pressure.
- OpenFOAM: a 2-room box joined by an open door with ΔT = 5 K, exchange within 20 % of
  (C_d/3)·W·√(g′H³) and neutral plane within 0.2 H of mid-height; CO₂ steady state equals
  source / outdoor-air flow within 5 %.
- Validation: plume against [Sankaran24]/[Licina14] profiles; door against [Steckler82].
