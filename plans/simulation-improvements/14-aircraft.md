# 14. Aircraft

Two cases, both tied to the airport work in [07](07-facilities.md) and [08](08-terminal.md):

1. **Cabin in flight or at the gate**: air distribution, comfort and air quality in a section of
   seat rows.
2. **Aircraft parked at the gate**: cooling a heat-soaked cabin with pre-conditioned air (PCA)
   from the ground through the jet bridge, and the boarding door open to the bridge and holdroom.
   In Singapore's heat this is the hardest case: ground operations are when cabins get hottest,
   and PCA is sometimes unavailable or unused [NASEM26].

**Why this changes:** C86 to C97 in the [README](README.md#changes-and-the-findings-behind-them). The
user asked for aircraft; the sources below set how.

## Geometry: a cross-section extruded along the fuselage

A cabin is a cross-section (floor, sidewall lining, overhead bins, crown) extruded along the
fuselage, which is today's pipeline (a footprint extruded upwards) turned on its side.

- `Room` gains `kind: cabin` with `section` (a polygon in the y–z plane), `length_m` and
  `axis: x`. `mesh_grid.py` builds the graded structured grid over the section's bounding box and
  keeps cells inside the polygon, as it does for footprints; the curved lining becomes a staircase,
  acceptable at the 3–5 cm cells near the lining that the graded grid allows.
- **Simulate a periodic section of seat rows, not the whole cabin.** The labs do the same: a
  4-row twin-aisle mockup [ZhangZ09], 7-row sections [You17], 10 rows with 100 thermal manikins
  [Lange22]. Supply and exhaust are balanced along the length, so there is little net flow down the
  fuselage [NRC02]. The two section ends are `cyclic` patches.
- Seats are obstacles (patterns from [01](01-room-files.md): `rows` with seat pitch and aisles);
  overhead bins and monuments (galley, lavatory) are obstacles or zones.
- **Starter templates** (`rooms/templates/cabin-*.yaml`): narrow-body single aisle (3-3, about
  3.5–3.7 m wide) and wide-body twin aisle (3-3-3 or 3-4-3, about 5.6–5.9 m), seat pitch
  0.76–0.81 m. These widths were recalled, not checked: confirm against the makers' airport
  planning documents (Airbus "Aircraft Characteristics", Boeing "Airport Planning") before use.
  No open cabin CAD was found [Liu12a], so templates are drawn from those documents.

## Supply, gaspers and exhaust

| Item | Model | Source |
| --- | --- | --- |
| Linear slot diffusers along the bins (an MD-82 diffuser has 280 slots of 22 × 3 mm) | One continuous strip inlet per diffuser along the bin edge, sized so both mass flow and momentum flux match (the momentum method of [04](04-devices.md)); jet aimed at the crown or bins to drive the two large cross-section vortices | [Liu12a, Liu13]; strip sizing is our judgement |
| Supply rate | ~10 L/s per passenger total (8.2 L/s per seat, 25 ACH in a mockup) | [Zaparoli03, ZhangZ09] |
| Outside air share | ≥ 0.25 kg/min per person (CS-25.831); 30–55 % recirculated through HEPA | [CS25, NRC02] |
| Gaspers | Round jet inlets, ~0.66 L/s each, per seat, on/off per scenario. They can raise or lower exposure depending on position | [You17] |
| Floor-level returns | Outlets along both sidewalls the full length | [NRC02] |
| Galley and lavatory extract | Fixed-flow outlets in those zones | [NRC02] |
| Supply temperature | ~20 °C in flight tests; design no colder than ~10 °C | [Liu13, NRC02] |

Measured slot velocities vary a lot from slot to slot [Liu12a], so expect spread in validation.

## Air at altitude

Cabin pressure altitude is up to 2,440 m (8,000 ft), about 75 kPa [NRC02]. At 22 °C cabin air
is then about **0.89 kg/m³** (ideal gas), not 1.2. The constants in `simulation/constants.py`
become functions of the scenario's `cabin_pressure_kpa` (default 101.3 for buildings) and
temperature:

- ρ from the ideal gas law; ν = μ/ρ (about 2.0 × 10⁻⁵ m²/s in flight); β = 1/T.
- Heat sources in W convert to temperature sources with ρ·cp at cabin density: the same watts
  give about 35 % more temperature rise than at sea level.
- Supply specified as mass flow (kg/min per passenger, as CS-25 states it) and converted at
  cabin density: 0.25 kg/min is 4.7 L/s at altitude against 3.4 L/s at sea level [NRC02].
- Parked at the gate: sea-level density (about 1.15 kg/m³ at 33 °C).

## People, turbulence and scalars

- **Passengers**: 70–83 W sensible each, as seated heated blocks (people level P2 in
  [05](05-people-and-openings.md)); validation manikins were 1.28 m sitting height, 1.334 m²
  [Liu13, NRC02, ZhangZ09]. Plumes change the cabin flow markedly from the empty case [Liu13].
- **Turbulence**: RNG k-ε did well in the empty, isothermal cabin but failed in places in the
  fully occupied, mixed-convection cabin, where LES did best and DES was acceptable at 20× the
  cost or more (LES: 1.5 months on 32 cores for 6 M cells) [Liu13]. A hybrid of k-ω near walls and
  RNG k-ε in the bulk is an option [You17]. Cabin flow is unsteady, low-speed and highly turbulent
  [Liu12b, ZhangTJ20]. So: steady RNG with buoyancy production stays the default; occupied-cabin
  velocities are reported with a ±30–50 % uncertainty note; a transient run (and the GPU LES tier
  of [10](10-validation.md)) is an option for a final check.
- **Scalars**: CO₂ and age of air as in [05](05-people-and-openings.md), reported **per seat**,
  since cabin ventilation is quoted per person. Aerosol and particle transport (Lagrangian) is out
  of scope; references for later: [Talaat21, Raposo22, Schmeling23].

## Comfort for cabins

ASHRAE 161 defers to ASHRAE 55 for comfort [NASEM26], so per-cell PMV and SET from
[06](06-comfort.md) apply, with cabin-specific checks added to the traffic lights of
[09](09-design-tools.md):

| Check (ASHRAE 161-2023, via [NASEM26]) | Limit |
| --- | --- |
| Operative temperature target | 18.3–23.9 °C |
| Maximum operative temperature | 26.7 °C in flight (and on the ground with entertainment off); 29.4 °C on the ground with entertainment on |
| Vertical difference within a seat | < 2.8 K |
| Horizontal difference within a zone | < 4.4 K |
| Sidewall and floor against air | within 5.6 K |
| Local air speed | < 0.36 m/s seated; < 0.30 m/s at draught-sensitive body areas |
| Relative humidity at cruise (for PMV input) | 10–20 % |

PMV was derived at sea-level pressure; a low-pressure correction exists and both a corrected PMV
and an adaptive model worked in 31 flights [Pang14]. Until that correction is implemented, cabin
PMV in flight is labelled "sea-level PMV" in the results.

## Aircraft at the gate

**Pull-down model (instant).** A lumped thermal model in `simulation/cabin_pulldown.py`, in the
manner of [Zaparoli03]: nodes for cabin air, seats, upper and lower fuselage, floor and
under-floor; solar on the crown (up to 1,200 W/m²) and through windows; passengers boarding;
supply from PCA (or the aircraft's own packs on APU). Output: cabin temperature against time and
whether the cabin reaches 23–26.7 °C within 30 minutes from a heat soak above 46 °C (the
certification-style requirement [NASEM26, Zaparoli03]). Example to reproduce: a 50 °C soak with
40 °C outside and 15 °C supply falls below 25 °C after about 2,000 s [Zaparoli03].

**PCA sizing check.** For wide-bodies in hot climates, PCA at 6.5 kg/s and 11.6 °C left an A380 cabin
stuck at 31 °C; reaching 22 °C needed about −18 °C supply [Aranjo12]. The pull-down model reports
the PCA flow and temperature needed for a given aircraft, load and weather, with PCA units as
library items ([07](07-facilities.md); vendor maximums such as 150 kg/min at −2 °C are inputs, not
claims we check). SAE ARP6986 (PCA through boarding bridges) is paywalled; buy it if PCA sizing
becomes a deliverable.

**CFD at the gate.** The 50 → 23 °C range (ΔT ≈ 27 K) strains the Boussinesq approximation
(βΔT ≈ 0.09). So:

1. Steady CFD snapshots at temperatures from the pull-down model (for example at 0, 5, 10, 20 and
   30 minutes) with the Boussinesq solver, each a normal run. The replay shows them as a series.
2. For a true transient: `buoyantPimpleFoam` with a perfect-gas equation of state, as an option.
   A coupled ground-cart, air-conditioning and cabin model was validated on an MD-82 on the ground
   [Yin16].

**Boarding door, jet bridge and holdroom.** No study of the three together was found. In the
terminal file ([08](08-terminal.md)) an aircraft is a space joined to its jet bridge by the
boarding door, and the bridge to the gate holdroom: openings of [05](05-people-and-openings.md),
door modelled with a buffer volume (the bridge itself). The network gives the exchange at once;
drill-down CFD of bridge plus cabin section shows where hot or cold air goes.

## Validation

None of the cabin datasets is published as numeric files: digitise from figures or ask the authors
(the Tianjin group published the MD-82 data).

| # | Case | Measured | Source |
| --- | --- | --- | --- |
| A1 | MD-82 first class, real aircraft | Per-slot diffuser velocities; 3D anemometer velocity on 6 sections and 304 aisle points (empty, isothermal); occupied case with 75 W manikins, 64 thermocouples, 20 °C supply, 565 m³/h | [Liu12a, Liu13] |
| A2 | Purdue 4-row twin-aisle mockup | Velocity, temperature, SF₆ tracer, particles, 83 W heated boxes | [ZhangZ09] |
| A3 | DLR twin-aisle mockup, 10 rows, 100 manikins | Two crown ventilation concepts | [Lange22] |
| A4 | Tianjin 7-row B737 mockup | PIV, POD of large-scale structures | [ZhangTJ20, ChenW17] |
| A5 | Cabin pull-down | Lumped model against published cool-down curves | [Zaparoli03, Yin16] |

Accept A1 occupied: temperatures within 1 K at 80 % of thermocouples; velocities within the
published RNG errors of [Liu13].

## The change

| File | Change |
| --- | --- |
| `simulation/room.py` | `kind: cabin`, `section`, `length_m`, `axis`; seat `rows`; gaspers; galley/lavatory extract; aircraft `type` |
| `simulation/air_properties.py` (new) | ρ, ν, β, ρ·cp from pressure and temperature; `constants.py` keeps today's sea-level values as defaults and design targets |
| `Scenario` in `simulation/room.py` | `cabin_pressure_kpa`, `phase` (`cruise`, `ground_pca`, `ground_apu`), supply as kg/min per passenger, gaspers on, entertainment on |
| `case/mesh_grid.py`, `case/select_cells.py` | Section polygon on the y–z plane, extruded along x; cyclic ends |
| `case/write_case.py` | Strip diffusers (momentum method), gasper jets, cyclic patches, air properties from the scenario |
| `simulation/cabin_pulldown.py` (new) | Lumped pull-down and PCA sizing |
| `simulation/terminal_network.py` | Aircraft, bridge and holdroom as spaces ([08](08-terminal.md)) |
| `case/summarise_results.py` | Per-seat CO₂, age of air, operative temperature; ASHRAE 161 checks |
| `rooms/templates/` | Narrow-body and wide-body cabin sections |
| `validation/` | A1–A5 |

## Tests

- `test_air_properties.py`: density at 75 kPa and 22 °C ≈ 0.89 kg/m³; 0.25 kg/min ≈ 4.7 L/s at
  altitude and 3.4 L/s at sea level.
- `test_mesh_grid.py`: a cabin section extrudes along x; cyclic ends paired.
- `test_cabin_pulldown.py`: reproduces the [Zaparoli03] example within 10 %; energy conserved.
- OpenFOAM: an empty, isothermal 4-row section converges and shows two cross-section vortices;
  energy balance within 1 % at cabin density.
- Replay: a cabin run and a gate snapshot series replay in six steps ([11](11-replay.md)).
