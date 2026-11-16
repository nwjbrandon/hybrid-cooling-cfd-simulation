# 9. Design answers: checks, sweeps, reports, calibration and surrogates

The consultant's real deliverable is a decision: "supply could be reduced" [MGX-R, MGX-W]. The
classroom paper goes further and optimises supply rates and vent angles against comfort and air
quality [BIAN25]. Commercial tools frame their output the same way: Schneider's per-rack "Cooling
check" and one-click report, Cadence's go/no-go deployment check, Big Ass Fans' "comfort with and
without fans" [IND]. This part makes the tool answer design questions directly.

**Why this changes:** C49 to C55, C73, C74, C83 and C110 in the [README](README.md#changes-and-the-findings-behind-them).

## Traffic-light checks

Every run (and the instant estimate, where it can) gets a check per object and per zone, green /
amber / red, shown on the 3D view and in a table:

| Object | Green | Amber | Red | From |
| --- | --- | --- | --- | --- |
| Occupied zone | Below 26 °C (or SS 553:2026 limit), ≥ 90 % of **valid** cells within ASHRAE 55 adjusted PMV ±0.5 (out-of-range cells reported separately, [06](06-comfort.md)) | 80–90 % | < 80 % or above 26 °C | [06](06-comfort.md) |
| Each diffuser | Throw reaches its zone, DR < 20 % below it | DR 20–30 % | Dumping (cold jet drops into the occupied zone) | [04](04-devices.md), [06](06-comfort.md) |
| Each fan | Cooling effect where people sit, speed within ASHRAE limits | Speed > 0.8 m/s without occupant control | Out of range for any comfort model | [06](06-comfort.md) |
| Each opening | Inflow below target | — | Infiltration load exceeds spare capacity | [05](05-people-and-openings.md) |
| Run quality | Converged, energy < 1 %, GCI < 5 % | Averaged (oscillating) | Not converged | [02](02-mesh-and-solver.md) |

## Sweeps and the minimum-supply finder

1. **Sweep** (`sweeps/*.yaml`, run by `simulation/sweep.py`): a base room and scenario, and
   values for one or two inputs (supply flow, supply temperature, fans on, fan speed). Each point
   is an ordinary run with its own replay; the sweep page plots the checks against the input.
2. **Minimum supply**: bracket with the instant estimate, then bisect with CFD (3 to 5 runs) for
   the lowest supply flow that keeps every check green. Report the fan energy saved
   (fan power ∝ flow³ for a fixed system, or from the duct network's fan curve in
   [04](04-devices.md)).
3. **With and without fans**: always offered as a pair, since that is the hybrid-cooling question.
4. **"Fan-first" preset** (C73): 24 °C with fans off against 26.5 °C with fans on, reporting the
   cooling energy and SET difference. In a Singapore zero-energy office this saved 32 % of cooling
   energy with no loss of satisfaction and fewer overcooling complaints [Kent23, Tartarini26].
   **What "setpoint" means here.** Today's scenario takes supply flow and temperature as inputs;
   there is no thermostat. A scenario may instead give `target_room_c`: the instant estimate solves
   for the supply temperature (holding flow) that gives that occupied mean temperature, then the CFD
   runs with it and reports the occupied mean it actually got. `target_room_c` is optional and
   defaults to none (today's behaviour).
5. **Setpoint × fan speed sweep**: tuning both together cut peak load 8–10 % with comfort held,
   better than setpoint alone [ZhangN23]. The surrogate (below) makes this sweep instant.

## Report export

One click from a run (or a sweep) writes a report, as Schneider and Cadence do [IND], laid out like
the consultant's [MGX-R]:

1. Purpose and decision ("Can supply be reduced?", "Do the fans keep the hall below 26 °C?").
2. Inputs: room, devices, loads, assumptions with their basis (from the YAML comments).
3. Method: solver, turbulence model, mesh and GCI, convergence, validation summary
   ([10](10-validation.md)). Commercial tools hide their solvers; we publish ours (decision 12).
4. Results: temperature, speed and PMV at 0.6, 1.2, 1.8 m and a section; draught, ΔT head-to-ankle,
   CO₂; traffic-light table.
5. Conclusion and recommendation (from the minimum-supply finder when run).

Built as a print view of the page (HTML to PDF in the browser, decision 6), so it uses the same
renderers as the viewer.

## Calibration against sensors

Cadence calibrates its twins to the real room; NTU's Kalibre wrapped a surrogate around data-centre
CFD and reached 0.75–0.81 °C mean error on two halls [IND, Kalibre20].

1. Import logger readings (CSV: time, x, y, z, T, RH, speed) for a room.
2. Report each sensor against the run's cell at that point.
3. Tune a few uncertain inputs (supply temperature and flow, heat gains, wall temperature,
   fan thrust) to minimise the error, using the surrogate below as the optimiser and CFD to
   confirm.
4. Store the calibrated values in the room YAML with a comment naming the dataset and date.

Needs measured data from a real room (none exists yet, [progress](progress.md)).

## Surrogate model (later)

Once sweeps have produced a few hundred runs of a room:

1. Start with POD (proper orthogonal decomposition) of the slice fields plus interpolation over
   the inputs; cheap and explainable.
2. Then (C74) a 3D Fourier neural operator or 3D U-Net on the structured grid, conditioned on
   setpoint, supply flows and temperatures, fan speeds and occupancy. Voxel-grid surrogates reached
   about 10 % field error at 10⁴–10⁵× speed [BIAN25, Sarkar25], FNOs generalised to unseen
   ventilation schedules [Ding25], and operator networks work with small datasets [GaoQ24]. Our
   structured grid is exactly the input such models need.
3. Per-device "component" models that are trained per fan or diffuser and aggregated suit the
   equipment library ([07](07-facilities.md)): 95 % of the field within 0.08 m/s and 0.4 °C in 2D
   [WangS25].
4. Benchmark the training code on the open BEAR-CFD dataset first [BIAN25, BEAR-CFD].
5. Show it as a **preview** with a "confirm with CFD" button and its error against held-out runs;
   fall back to CFD outside the training range.
6. Use: approximate slices as you type, and the optimiser for calibration and minimum supply.
   Sensor-to-field reconstruction with physics-informed networks is the later route to a live
   digital twin [WeiOoka23].

## Tests

- `test_checks.py`: each traffic light from fixture summaries.
- `test_sweep.py`: sweep file expands to runs; bisection stops within tolerance on a mocked
  monotonic response.
- By hand (checklist in [11](11-replay.md)): the report view renders for a fixture run.
- `test_calibration.py`: recovers a known supply temperature from synthetic sensor data.
