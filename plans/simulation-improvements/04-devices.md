# 4. Supply devices, fans and ducts

The tool gets each device's **flow** right and its **momentum** wrong, and momentum sets throw,
jet speed and draught: the maximum occupied-zone speed scales with the square root of supply
momentum [Nielsen92].

- **Ceiling diffusers** spread flow over the gross face (Q/A_gross), with radial speed 2.5 × the
  downward speed. Real diffusers discharge through an effective area A_k of roughly 10–20 % of the
  face, so momentum is 2 to 4 times too low and the near-field speed 1.4 to 2 times too low
  [SrebricChen02, Zhang09]. On a 25 cm grid the 5 cm-thick ceiling jet can't stay attached either.
- **Fans** hold a fixed velocity Q/A_disc in a disc of cells. Downstream speed then depends on
  how big the disc is drawn (a 0.3 m disc gives about 4 m/s at 2 m; a 0.6 m disc about 2 m/s).
  This explains the 2.6 m/s against the study's 1.08 m/s. For a bladeless fan the marketed flow
  is mostly entrained air, not flow through the nozzle, so it is not a usable input.
- **Ducts**: flow is split between diffusers in proportion to their design flows, so the duct is
  assumed perfectly balanced. It isn't: in [MED] the first of four outlets got 12 % instead of 25 %.

**Why this changes:** C14 to C20, C68 and C72 in the [README](README.md#changes-and-the-findings-behind-them).

## Diffusers and grilles: the momentum and box methods

General recipe, the momentum method [SrebricChen02, ChenMoser91]:

1. Inlet patch over the gross face with `flowRateInletVelocity` (or `swirlFlowRateInletVelocity`),
   so the mass is exact.
2. A `vectorSemiImplicitSource` on the first cell layer in front of the face adds the missing
   momentum: ΔM = ρQ · [(Q/A_k)·d̂ − (Q/A_gross)·n̂], d̂ the discharge direction from the
   catalogue, ramped in over the same 300 iterations as heat sources (`HEAT_RAMP_ITERATIONS`).

Where the grid can't resolve a device, use the **box method** [Nielsen92, Huo00]: prescribe the
jet's velocity, temperature and k on the faces of a small box around it, from the catalogue's
throw, V_x = K·Q / (x·√A_k).

| Device | Model | OpenFOAM | Minimum cells |
| --- | --- | --- | --- |
| Ceiling 4-way / square | Momentum method; box method on coarse grids | Gross patch + ΔM along the ceiling (0–5° down) in 4 (+4 diagonal) directions; box ≈ 1.2 × 1.2 m on coarse | 4–6 across; 5–10 cm at the ceiling [SrebricChen02] |
| Swirl | 6 sectors with equal flow [ZhouHaghighat07] | `swirlFlowRateInletVelocity` + ΔM | 6+ across (≤ 10 cm) |
| Linear slot | Box method (momentum method decays too fast here) [SrebricChen02] | `fixedValue` wall-jet profile on a box face ~0.36 m out | 3 across the jet |
| Sidewall grille with deflection | Momentum method with A_k and vane angle | Open faces ≈ A_k, U with tangential part tan θ × normal | 4 across height |
| Long-throw jet nozzle (terminals) | Box / prescribed velocity at 5–10 D downstream; cold-jet drop follows the Archimedes number [Nielsen92, Gowreesunker13] | `codedFixedValue` Gaussian profile on box faces | 5 across where it enters the occupied zone |
| Displacement panel | Random open/blocked faces, open fraction = effective area ratio [Zhang09] | `topoSet` random face selection | cells several times smaller than the face |
| UFAD floor swirl | Sectors or open/blocked faces [Zhang09, Lee09] | Floor patch + swirl + ΔM | 5–10 cm near the floor |
| Perforated floor tile | Momentum source above the tile (ρQ²/(φA)) | Gross patch + `vectorSemiImplicitSource` | 1 cell above the tile |

`Supply` in `room.py` gains `kind` (`ceiling_4way`, `swirl`, `slot`, `grille`, `nozzle`,
`displacement`, `floor_swirl`, `floor_tile`), `effective_area_m2` (catalogue A_k; default by kind
with a warning), `discharge_angle_deg` (like the classroom paper's 45–135° vents [BIAN25]),
`throw_m` and `throw_constant` where the box method needs them. Today's `throw: radial` maps to
`ceiling_4way`.

## Fans: fixed thrust, not fixed velocity

Replace `vectorFixedValueConstraint` with a **fixed thrust** body force. A thrust-based "implicit"
ring model beat a fully resolved sliding-mesh blade model against measurements, at a fraction of
the cost [Babich17, Babich22].

| Fan | Model | OpenFOAM | Notes |
| --- | --- | --- | --- |
| Ceiling fan (~1.5 m) | Actuator ring/disc, axial + swirl thrust | `vectorSemiImplicitSource` (thrust in N, swirl component) or `actuationDiskSource` (`Froude`/`variableScaling`) | Disc 0.3 m below the ceiling [Babich22]; 6+ cells across, so 25 cm is OK |
| HVLS (3–7 m) | Actuator disc | `actuationDiskSource`, Ct from rated thrust (AMCA 230 thrust test) | 12–28 cells across at 25 cm |
| Bladeless / pedestal | **Default (decision 2): B**, a solid body cut out, intake patch and jet patch at the primary flow (~38 L/s), thrust added as ΔM, T and k carried across with `outletMappedUniformInlet`. **Fallback A** when the body is under 2 cells across on the chosen grid: an actuator disc of the nozzle size with the same calibrated thrust | B is the study's "inlet/outlet pair" [MGX-R] | Momentum matters more than area: a 0.3 m loop is ~1 cell at 25 cm |

**Swirl, hub and speed steps** (C68). Babich et al.'s implicit model used axial 55 N/m³ and swirl
8 N/m³ on a ring 0.3 m below the ceiling with a solid hub, and needed a separate momentum value for
each speed setting [Babich22]. So `Fan` stores thrust and swirl **per speed step**, and the hub is a
small blocked cell zone. HVLS fans run downward and upward as separate calibrated sources;
upward running lowers air movement and dilution at low speeds [Yang23]. Resolved-blade runs (overset
meshes matched data at about 2.5× lower cost than sliding meshes [FanTransient26]) are used only
offline, to calibrate a source when no measurements exist.

**Per-diffuser supply** (C72). Each supply may carry its own temperature and flow: measured terminal
vents differ widely, and air-velocity measurements overstated supply flow by 10–34 % [Yan24,
Soultanzadeh25]. Measured diffuser flows are treated as uncertain inputs in the bands of
[02](02-mesh-and-solver.md).

**Calibration.** For a round jet the centreline speed decays as u_c(x) = B·U₀·D / x with
B ≈ 5.8 [Hussein94] *(to verify)*, where U₀ is the equivalent uniform exit speed over diameter D.
Thrust is T = ρ·U₀²·πD²/4, so from a measured centreline speed u_c at distance x of 1–2 m:
**T = ρ·(π/4)·(u_c·x / B)²**. (The π/4 matters: dropping it changes thrust by about 27 %.)

**Units in OpenFOAM.** The incompressible momentum equation is per unit mass, so a thrust T in N
spread over a zone of volume V enters `vectorSemiImplicitSource` (`volumeMode absolute`) as
**T/ρ** (m⁴/s²), and the diffuser ΔM likewise divided by ρ; as heat sources are already divided by
ρ·cp (`write_case.py` `_sources`).

**Schema.** `Fan` gains `kind` (`ceiling`, `hvls`, `bladeless`, `disc`) and
`speeds: [{name, thrust_n, swirl_n, flow_m3_h, power_w}]`, one entry per speed step. The scenario
gains `fan_speed` (a speed name, default the highest); `fans_on` stays. Today's
`fan_flow_m3_h` stays for old files and old runs: when a fan has no `speeds`, its thrust is derived
from `fan_flow_m3_h` and the disc area (T = ρ·Q²/A, the same momentum the fixed-velocity model
puts in), with a warning that it is uncalibrated. The instant estimate keeps using flow and power. A short hot-wire traverse of the actual bladeless unit is the most useful measurement to
collect (no independent bladeless data was found [Jafari16]).

**Stability.** Semi-implicit source, ramped over the 300-iteration source ramp, spread over a ring of cells rather
than one to four. The fixed-velocity fan stays as a fallback per room (`fan_model: fixed_velocity`)
so no room regresses. `meanVelocityForce` is not used: it drives a domain-mean flow, not a local fan.

**Validation data** ([10](10-validation.md)): Buckle et al. 2026, six 1.32 m fans in a Singapore
office, 14 configurations, hot-wire grid at 0.1/0.6/1.1/1.7 m (figshare doi:10.6084/m9.figshare.32354610)
[Buckle26], first choice; Liu et al. 2018 (single and double 1.52 m fans,
~20,000 points, Dryad doi:10.6078/D1V67R) [Liu18]; Gao et al. 2017 (desks and partitions)
[Gao17]; Luo et al. 2021 (207,080 samples in four buildings) [Luo21]; Chen et al. 2020 (sidewall
jet with a ceiling fan, the hybrid case) [Chen20].

## Duct network

A 1D resistance network computes each diffuser's real flow (the "higher abstraction where flow is
simple" idea of [TAK23]), driven by the [MED] finding.

| File | Change |
| --- | --- |
| `simulation/room.py` | Optional `ducts`: nodes, segments (length, width × height or diameter, roughness), fittings (bend, tee branch/straight, damper with K), the fan's flow or a fan curve, and which supply each terminal feeds |
| `simulation/duct_network.py` (new) | Darcy–Weisbach (Colebrook friction) + K·ρv²/2 per fitting; Newton on node pressures; returns flow per terminal, fan static pressure, max duct velocity |
| `simulation/loads.py` | Supply flows from the network when `ducts` is present, else the proportional split |
| `index.html` | In **Room and loads**: flow per diffuser against design; warning below 80 % of design; duct speed above 5 m/s flagged for noise [MED] |

## Tests

- `test_write_case.py`: momentum source magnitude for a known A_k; box faces for a slot;
  actuator disc thrust; bladeless pair patches.
- `test_duct_network.py`: a straight duct against hand Darcy–Weisbach; a 4-outlet run without
  dampers splits unevenly with the first outlet lowest (as [MED]); adding dampers balances
  within 10 %.
- OpenFOAM: single ceiling fan in a chamber against [Liu18] profiles at 0.1, 0.6, 1.1, 1.7 m;
  office peak speed at 1.2 m within 0.7–1.5 m/s after calibration.
