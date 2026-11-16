# 15. Cars, buses and trains

Vehicle cabins share most of their method with rooms and aircraft cabins ([14](14-aircraft.md)),
with three differences that matter:

- **Sun dominates.** Glazing brings 50–75 % of a car's heat gain [Farrington, via Vehicles review],
  and sun lands directly on occupants (259.5 W/m² measured on a driver's face [Zhou19]).
- **Doors open constantly** on buses and trains, at every stop.
- **Comfort is non-uniform and transient**, so PMV is weak; the automotive industry scores
  **equivalent temperature** per body segment instead [Hintea14, ISO14505].

**Why this changes:** C98 to C110 in the [README](README.md#changes-and-the-findings-behind-them).
The user asked for cars, buses and trains; the sources below set how.

## Geometry

| Vehicle | Approach | Domain |
| --- | --- | --- |
| Bus (city, coach) | Cross-section extruded along the length (as for aircraft); seats, wheel arches, AC unit and luggage racks as obstacles | Whole bus (10–12 m) |
| Train car (MRT, intercity) | Cross-section extruded; gangway ends as boundaries: `cyclic` for identical neighbouring cars, or a pair of fixed-pressure openings | One car |
| Car | Not prismatic: a box with the dashboard, windscreen rake, footwells and seats cut out as staircased obstacles (the graded grid refines near them); a template, not a free-form CAD import | 4 occupants, ~3 m³ [Khatoon17, Kaushik12] |

`Room.kind` gains `bus`, `train_car` and `car`. Bus and train use the `section` + `length_m`
extrusion of [14](14-aircraft.md). The car uses an ordinary footprint plus a `body` list of cut
shapes (dashboard wedge, windscreen rake as a sloped staircase, footwells), all from a template.

**Templates** (`rooms/templates/`): city bus (12 m, two doors), coach, MRT car (4 doors per side),
intercity car, small and mid-size car. Dimensions from published vehicle data, to confirm; no
open CAD is assumed.

Suggested cells (no published cell counts were found): 10–20 mm at vents and heads, 30–50 mm in the
core, via the graded grid ([02](02-mesh-and-solver.md)).

## Vents and air systems

| Vehicle | Model | Defaults | Source |
| --- | --- | --- | --- |
| Car: face (dashboard) louvres | Box or momentum source tilted to the louvre angle ([04](04-devices.md)) | Blower 0.12 m³/s (432 m³/h) at medium; supply settles near 10 °C after ~40 min | [Zhou19] |
| Car: foot vents, windscreen defrost | Small share of flow in cooling mode | — | [Khatoon17] |
| Bus: ceiling duct with slot or nozzle rows; front or rear return | Momentum method per slot row | 70.8 m³/min into 56.6 m³ (~75 ACH); slots 0.229 × 0.025 m; one 1.22 × 0.46 m return | [ZhangZ20bus] |
| Bus: shuttle-bus outlet jets | — | Up to 9.1 m/s at 13.6 °C | (Malaysian study, abstract) |
| Train: roof unit feeding ceiling slot or perforated diffusers; floor or footrest exhaust, part recirculated | Momentum method; recirculation split | 9.6 L/s per seat (~27 ACH), supply 14–16 °C [Mommert26]; ICE: ≥ 20 m³/h fresh air per seat, 15 above 26 °C outside [Schmeling22] | [Mommert26, Schmeling22] |

All three expose the **fresh-air / recirculation split** as a parameter; the CO₂ scalar of
[05](05-people-and-openings.md) then gives dilution directly.

## Sun and radiation

`buoyantBoussinesqSimpleFoam` has no radiation, and vehicles need solar more than rooms. Two
options (decision 15):

- **(a) Chosen: precomputed solar on surfaces.** Extend the sun patches of
  [03](03-heat-and-envelope.md): cast rays from the sun direction through each glazing panel
  (with its solar transmittance) onto interior surfaces and occupants; apply the absorbed flux as
  `externalWallHeatFluxTemperature` with `mode coefficient` (outside air temperature and a
  speed-dependent outside h) plus an added heat flux. Per-point MRT and SolarCal from
  [06](06-comfort.md) then give the occupant effect. Reuses the pipeline.
- **(b) Later: a radiation variant** on `buoyantSimpleFoam` with `solarLoad` and `fvDOM`/`viewFactor`,
  as commercial cabin work does (RNG k-ε with DO or S2S [Vehicles review]).

| Input | Default | Source |
| --- | --- | --- |
| Lab solar load | 900 W/m² | (Claytex, abstract) |
| Windscreen solar transmittance | ~0.45–0.6 clear laminated; ~0.4 solar-control | *(to verify)* |
| Solar-reflective glazing benefit | −2.2 °C breath temperature (windscreen only); −2.7 °C (all glass) | [NREL01] |
| Outside h | ≈ 5.7 + 3.8·V W/m²K (parked ~10; 50 km/h ~59) | McAdams form *(to verify)*; [Fayazbakhsh13] |
| Hot soak, 1 h in sun | Cabin air 47 °C; dashboard 69 °C; seats 51 °C (Arizona) | [Vanos18] |

The scenario gains `speed_kmh` (sets outside h), `sun_azimuth_deg`, `sun_altitude_deg`,
`parked: true|false`.

## People and crowds

- Seated passengers: 85 W sensible (DLR train lab, citing EN 14750) [Mommert26]; drivers and
  car occupants as seated blocks (P2 of [05](05-people-and-openings.md)).
- Standing passengers on buses and MRT: blocks about 0.3 × 0.3 × 1.7 m at 4 per m² normal, 6–8
  exceptional (EN 15663 via a secondary source) [EN15663]; standing heat higher than seated
  *(to verify)*.
- Convective share in the air, radiant share on surfaces, as for rooms ([03](03-heat-and-envelope.md)).

## Doors at stops

| Level | Model | Use |
| --- | --- | --- |
| Steady | Door patches open (`prghTotalPressure`, `inletOutlet` at outdoor or platform T and CO₂), with the door formula Q ≈ (C_d·W·H/3)·√(g·H·ΔT/T), C_d ≈ 0.6, as a check (≈ 0.35 m³/s for a 1.2 × 2 m door at ΔT = 8 K) | "Doors open" snapshot |
| Cycle | Transient sub-run: 20 s open, 120 s closed [Ravindra20], door as a blocked/open cell zone switched in time (O3 of [05](05-people-and-openings.md)); report the average over cycles | Bus route, MRT line |
| Singapore stations | Underground: platform screen doors, platform about 25 °C. Elevated: open air at 30–34 °C with sun on the car [MOT24] | Platform state per stop |
| Air curtain at bus doors | Slot jet over the door (from [05](05-people-and-openings.md)); in a Singapore minibus it cut AC power 20–28 %, where AC can take up to 40 % of the traction battery | [BusCurtain20] |

A route is a list of stops (dwell time, platform type, minutes between); the cycle run uses it.

## Pull-down

Long soaks are impractical in transient CFD; practice is a steady soak and then a transient
cool-down [SAE16]. Reuse the lumped pull-down model of [14](14-aircraft.md) (`cabin_pulldown.py`,
generalised: nodes for air, seats, dashboard or floor, roof, glazing), seeded by a steady CFD soak,
with steady CFD snapshots along the curve. Comfort indices are trusted only once air temperature
changes by less than 1.5 °C/min [Hintea14].

## Comfort for vehicles

| Metric | Use | Source |
| --- | --- | --- |
| Equivalent temperature T_eq per body segment (ISO 14505-2, SAE J2234), scored on Nilsson's comfort-zone diagrams | Primary for cars | [Hintea14, Rolle22, ISO14505, SAEJ2234] |
| Neutral temperature 24.6 °C (21.5 + 0.11 × 28 °C Singapore mean) | Bus and MRT target | [Stuke14] |
| Per-cell PMV / ASHRAE 55 | Secondary, labelled "indicative in non-uniform cabins" | [Hintea14] |
| Main flow speed < 0.5 m/s (metro) | Draught check | (Urban Mass Transit 2025, abstract) |
| EN 14750:2024 (urban and regional rail), EN 13129 (main line) comfort zones | Trains | [EN14750, EN13129] (paywalled: buy before encoding) |
| Singapore MRT about 25 °C | Train target | [MOT24] |

Nilsson's model correlated r = 0.93 with drivers' votes; PMV r = 0.91 but only while temperature
changes slowly [Hintea14]. **T_eq per segment** needs a body: occupants in vehicles default to
segmented blocks (head, torso, arms, legs) with surface heat flux, and T_eq = T_s − Q/h_cal per
segment, with h_cal from the ISO 14505-2 calibration (constants *to verify* in the standard).

## Validation

| # | Case | Measured | Source |
| --- | --- | --- | --- |
| B1 | Car on road and parked (Purdue/Tianjin) | Supply, air and surface temperatures; solar per body segment; local speeds; sensation votes | [Zhou19, Zhou20] |
| B2 | City bus (Michigan) | HVAC flows; aerosol decay with HVAC, windows, doors; CFD | [ZhangZ20bus] |
| B3 | DLR ICE 2 car in a climate chamber | Tracer gas and aerosol per seat; full HVAC description | [Schmeling22] |
| B4 | DLR generic train lab | 24 heated manikins; six inlet concepts | [Mommert26] |
| B5 | UK intercity carriage in service | CO₂, salt aerosol, CFD | [Woodward22] (download by hand) |
| B6 | Electric bus door cycle | Calibrated steady model plus door cycle | [Ravindra20] |

## Fast answers

A machine-learning surrogate of car cabin temperature answered in 9 ms against 30 min of CFD,
accurate with 200 training runs and still trending right with 50 [ZhangT22]. The surrogate of
[09](09-design-tools.md) applies unchanged: a set of steady runs, then a fitted model.

## The change

| File | Change |
| --- | --- |
| `simulation/room.py` | `kind`: `bus`, `train_car`, `car`; `body` cut shapes; glazing panels with solar transmittance; doors with a stop cycle; segmented occupants |
| Scenario | `speed_kmh`, sun direction, `parked`, fresh-air share, route (stops) |
| `simulation/solar.py` (new) | Ray cast of sun through glazing onto interior surfaces and occupants; absorbed flux per patch |
| `case/write_case.py` | Speed-dependent outside h; solar flux on patches; door cycles (transient sub-run) |
| `simulation/equivalent_temperature.py` (new) | T_eq per segment; Nilsson zones |
| `simulation/cabin_pulldown.py` | Generalised from aircraft to vehicles |
| `rooms/templates/` | City bus, coach, MRT car, intercity car, small and mid-size car |
| `validation/` | B1–B6 |

## Tests

- `test_solar.py`: a beam through a horizontal skylight lands on the floor area below it; total
  absorbed equals incident × transmittance × area.
- `test_equivalent_temperature.py`: T_eq against a hand-worked case from the standard (once bought).
- `test_cabin_pulldown.py`: a parked car soak reaches the Arizona-style values in [Vanos18] within
  15 % for matching inputs.
- OpenFOAM: a bus with doors open converges; door exchange within 20 % of the formula.
- Replay: a door-cycle run replays with time-labelled snapshots ([11](11-replay.md)).
