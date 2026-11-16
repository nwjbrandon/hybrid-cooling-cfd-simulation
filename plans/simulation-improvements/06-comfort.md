# 6. Comfort and air quality outputs

The comfort maths in `simulation/room_comfort.py` is broadly right: `v_relative` is applied once,
the relative speed is correctly passed to `cooling_effect`, and subtracting the cooling effect from
air and radiant temperature then scoring at 0.1 m/s is the ASHRAE 55 method. Checked against the
pythermalcomfort 4.8.1 source [PTC]. This part fixes one bug, labels the results correctly,
stops scoring outside each model's range, replaces the room-wide radiant temperature, and adds the
metrics the standards use.

**Why this changes:** C29 to C37 in the [README](README.md#changes-and-the-findings-behind-them).

## Fixes to `room_comfort.py`

| # | Finding | Change | Source |
| --- | --- | --- | --- |
| 1 | **Bug:** adjusted PMV scores every cell at 0.1 m/s, including still cells where the cooling effect is 0 (e.g. 0.44 instead of 0.49 at 26 °C, 0.05 m/s) | Compute CE once per cell (directly, or from the lookup table in [12](12-performance.md)), then score adjusted PMV with `pmv_ppd_iso`/ASHRAE core at `vr = where(CE > 0, 0.1, vr)` and `tdb, tr` minus CE: the rule `pmv_ppd_ashrae` uses internally (lines 191–199). Don't call `pmv_ppd_ashrae` in production (it recomputes CE per cell, so the lookup and failure counting can't be used); use it as the **test oracle** | [PTC] `models/pmv_ppd_ashrae.py` |
| 2 | Adjusted PMV is an ASHRAE method; ISO 7730 has no cooling-effect method | Label it "PMV (ASHRAE 55-2023, elevated air speed)"; plain stays "PMV (ISO 7730)" | [ASHRAE55], [ISO7730] |
| 3 | ASHRAE's threshold is 0.1 m/s since Addendum c (2021) | Keep 0.1 | [ASHRAE55-c] |
| 4 | Cooling effect returns 0 with a warning when its solver fails; the code hides warnings | Count failed cells; report them | [PTC] |
| 5 | Plain PMV is valid for 0–1 m/s (ISO); ASHRAE for 0–2 m/s, and 0.8 m/s when occupants can't control the fans | Compute a validity mask (`limit_inputs=True`); report the **out-of-range share** separately instead of counting those cells as comfortable or not | [ISO7730], [PTC] `_internal/ashrae55.py` |
| 6 | The per-height card shows a comfort share for the 2.5 m slice, above the occupied zone (0.1–1.8 m) (`index.html`) | Don't show a comfort share above 1.8 m; keep the occupied share as today, over the 0.1–1.8 m **volume** (`summarise_results.py`) | [ISO7730] |
| 7 | "|PMV| ≤ 1" is not a standard category | Show ISO categories A ±0.2, B ±0.5, C ±0.7, and ASHRAE ±0.5; keep ±1 only as "the consultant's criterion" | [ISO7730] |
| 8 | Dynamic clothing | ASHRAE path: static clo at 1.1 met (no change below 1.2 met). ISO path: `clo_dynamic_iso` as a sensitivity case only | [PTC] |
| 9 | Defaults: 0.5 clo is optimistic for Singapore offices | Default 0.7 clo for offices; keep 0.5 as a scenario | [Schiavon17] |

## Mean radiant temperature per point

The room-wide area-weighted value hides warm windows: a single-glazed window at U 5.7 sits at
about 31 °C inside on a 33 °C day, which moves the radiant temperature by several kelvin for seats
near it [Awbi92]. Replace it with ISO 7726 angle factors at every slice cell:

- T_r⁴ = Σ F_p→i · T_i⁴ (kelvin), over the room's surface patches, with surface temperatures from
  the CFD wall patches ([03](03-heat-and-envelope.md)).
- Angle factor of a rectangle (sides a, b, distance c, seen from a corner of its projection):
  F = F_max·(1 − e^{−(a/c)/τ})·(1 − e^{−(b/c)/γ}), τ = A + B(a/c), γ = C + D(b/c) + E(a/c); split
  each surface into four sub-rectangles around the projected point and add or subtract them.
- Constants (seated / standing, vertical and horizontal surfaces) from ISO 7726 Table C.1
  (Cannistraro et al. fit). The values in the research notes were recalled; **check them against
  the standard before use**.
- Average over four facing directions when the posture's orientation is unknown.
- Sun on a person: SolarCal, ΔMRT = ERF / (f_eff·h_r), f_eff 0.696 seated / 0.725 standing
  [Arens15, ASHRAE55 App. C], for cells in the sun patch.

`mean_radiant.py` keeps the room-wide value for the instant estimate only; the new
`simulation/radiant_field.py` does the per-point version, vectorised in numpy.

## Metrics to add

pythermalcomfort 4.8.1 has no draught-rate function, so DR is written in-house.

| Metric | Formula | Limits (A / B / C) | Source |
| --- | --- | --- | --- |
| PPD | 100 − 95·exp(−0.03353·PMV⁴ − 0.2179·PMV²) | < 6 / 10 / 15 % | [ISO7730] |
| Draught rate | DR = (34 − t_a)(v − 0.05)^0.62 (0.37·v·Tu + 3.14), Tu = 100·√(2k/3)/|U| | < 10 / 20 / 30 %; valid 20–26 °C, v < 0.5 m/s; masked in fan jets (fans are wanted air movement) | [ISO7730] |
| Head-to-ankle ΔT | 0.1 → 1.1 m seated, 0.1 → 1.7 m standing; PD = 100 / (1 + exp(5.76 − 0.856·Δt)) | Δt < 2 / 3 / 4 K | [ISO7730, ASHRAE55] |
| Ankle draught | PPD = e^y/(1+e^y), y = −2.58 + 3.05·v_ankle − 1.06·TS | ≤ 20 %; only when vr < 0.2 | [ASHRAE55], `ankle_draft` |
| Floor temperature | PD = 100 − 94·exp(−1.387 + 0.118·t_f − 0.0025·t_f²) | 19–29 °C (A/B) | [ISO7730] |
| Radiant asymmetry | From the per-point plane radiant temperatures | Warm ceiling < 5 K, cool wall < 10 K (A/B) | [ISO7730] |
| Operative temperature | t_o = A·t_a + (1 − A)·t_r, A = 0.5 / 0.6 / 0.7 by speed | — | [ISO7730] |
| SET | `set_tmp` | — | [PTC] |
| ADPI | θ = (t_x − t_c) − 7.66(v_x − 0.15); share with −1.7 < θ < 1.1 K and v < 0.35 m/s | ≥ 80 % (cooling); reported, not pass/fail with fans | [ASHRAE113] |
| CO₂, age of air, local RH | From [05](05-people-and-openings.md) | SS 554 limits (to confirm) | [SS554] |

## Singapore criteria

SS 553:2016 allowed operative temperature up to 26 °C and air movement up to 0.3 m/s with
air-conditioning [Lipczynska18]. **SS 553:2026** revises the design temperature, RH and maximum air
speed, and adds allowances for elevated air speed; its values aren't public. Buy SS 553:2026 and
SS 554:2026 and put their limits in `simulation/constants.py` (to verify, [progress](progress.md)).
Until then: below 26 °C, RH ≤ 65–70 %, and fans judged by ASHRAE 55's elevated air speed method.
Studies in Singapore found 26 and 29 °C with fans equal to or better than 23 °C without
[Schiavon17, Lipczynska18].

## Speed

Cooling effect takes about 1 s per 20,000 cells (root-finding per cell). RH, met and clo are fixed
per run, so tabulate CE over (t_a, t_r, v) once per run and interpolate; see
[12](12-performance.md).

## Tests

- `test_room_comfort.py`: the still-cell case (0.49, not 0.44); in-house adjusted PMV matches
  `pmv_ppd_ashrae(model="55-2023")` within 0.01 on a grid of inputs (the oracle); out-of-range mask at 1.5 and 2.5 m/s; failure count.
- `test_radiant_field.py`: angle factors of a closed box sum to 1; point at the room centre with
  uniform surfaces gives that temperature; near a warm window MRT rises.
- `test_comfort_metrics.py` (new): DR, PD, ADPI against hand-worked values from the standards.
