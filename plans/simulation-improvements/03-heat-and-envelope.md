# 3. Heat sources and the envelope

Today every watt of sensible heat (people, lights, equipment, walls, sun) goes into the air as a
volumetric source. The room's energy balance comes out right, because with adiabatic walls all
absorbed radiation is eventually convected back to the air. The distribution comes out wrong:
people are about 70 % radiant and only 30 % convective, so plumes above people and lights are two
to three times too strong, which overstates stratification and plume speeds [ASHRAE-RTS,
Jiang-AIVC, Brohus96]. Outdoor heat is also fixed before the run and can't respond to the air
beside the wall. The consultant's study instead used an external domain at 33 °C [MGX-R].

**Why this changes:** C10 to C13 in the [README](README.md#changes-and-the-findings-behind-them).

## Split each gain into convective and radiant parts

| Source | Radiant / convective | Source |
| --- | --- | --- |
| People (seated, ~70–75 W sensible) | **70 / 30 default** (ASHRAE RTS table, checked); sources range to ~45 / 55 | [ASHRAE-RTS] 70/30; [Srebric07] 70/30; [Brohus96] ~40 W convective of ~70 W (≈ 45/55). Run a sensitivity case at 50/50 |
| Suspended fluorescent | 67 / 33 | [ASHRAE-RTS] |
| Recessed, unvented | 59 / 41 | [ASHRAE-RTS] |
| LED | 50 / 50 unless the maker states it (assumption, no standard value) | — |
| Office equipment with a fan | 20 / 80 | [ASHRAE-RTS] |
| Equipment without a fan | 50 / 50 | [ASHRAE-RTS] range 20–80 |
| Solar through glazing | 100 radiant (lands on floor and furniture) | — |
| Conduction through walls | Through the wall surface itself (below) | [ASHRAE-RTS] walls 63/37 |

`HeatSource` and `PeopleGroup` gain `radiant_fraction`, overridable per object, and `HeatSource`
gains an optional `subtype` (`led`, `fluorescent`, `with_fan`) that picks the default. **`kind`
stays `lights` | `equipment`** (the `Literal` in `room.py` and the filters in `loads.py` don't change),
so old rooms and old runs' `request.json` still validate. Fan motor heat (`kind="fan"` in
`loads.py`) defaults to 0 % radiant (it is in the air stream).

- **Convective part**: stays a volumetric source in the object's cells, as today.
- **Radiant part**: becomes a uniform heat flux on the room's surfaces, area-weighted (floor,
  ceiling, walls, obstacle tops). Later refinement: weight by view factor from the source.
  With people as bodies ([05](05-people-and-openings.md)), the convective part goes on the body
  surface.

A radiation model in the solver (`fvDOM` or P1) needs `buoyantSimpleFoam` with a Boussinesq
equation of state, not `buoyantBoussinesqSimpleFoam`. It stays out of scope (decision 13); the split
gets most of the benefit at no cost.

## Walls that respond

| Item | Today | New |
| --- | --- | --- |
| External wall (opaque) | Heat source in the cells beside the wall, sized from the estimate | Own patch `extwall_<i>` with `externalWallHeatFluxTemperature` (`mode coefficient`, `Ta` = outdoor, `h` = outside film 25 W/m²K, `thicknessLayers`/`kappaLayers` giving the wall's U), `kappaMethod lookup` with `kappa` from ρ·cp·α |
| Glazing | Part of the same source | Own patch `glass_<i>` on the window share of the wall (a band at sill to head height) with its own U |
| Sun | Heat source in the air by the glazing | Radiant: heat flux on a floor patch `sun_<i>`, the glazing projected along a fixed sun direction (from wall azimuth and a design sun altitude) |
| Internal walls | Adiabatic | Unchanged |
| Wall `alphat` | `calculated` | `alphatJayatillekeWallFunction` on every patch that carries heat |

The heat balance in `energy_balance.py` stays the instant estimate. The CFD energy check
compares heat removed with internal gains plus the heat the wall patches report
(`wallHeatFlux` function object if it works with the incompressible solver *(to verify)*; otherwise a coded function object summing ρ·cp·(α + α_t)·snGrad(T)·|S_f| per patch), not a pre-computed wall gain.

**Risk and fallback.** The Boussinesq solver's T equation is kinematic (K·m/s fluxes) and has no
`kappa` field, so `externalWallHeatFluxTemperature` with `kappaMethod lookup` needs a registered
`kappa` *field*, not a number *(to verify; spike first on the sealed box, risk 2 in the README)*.
The fallback, which needs nothing new from OpenFOAM: a `codedMixed` (or `fixedGradient` updated
each iteration) T condition with gradient q / (ρ·cp·(α + α_t)), where q = U·(T_out − T_wall)
for walls and the absorbed flux for sun and radiant shares. The same conversion applies to the
body surface fluxes in [05](05-people-and-openings.md).

The external domain the consultant used (outdoor air around the room) is not copied: it adds
cells for an effect the wall boundary gives directly (decision 4). Openings to outdoors in
[05](05-people-and-openings.md) are different: there the outdoor air does flow in.

## The change

| File | Change |
| --- | --- |
| `simulation/room.py` | `radiant_fraction` on heat sources and people; `kind` values above; glazing sill and head heights |
| `simulation/loads.py` | `HeatLoad.convective_w`, `radiant_w`; walls carry U, area and glazing geometry, not a conductance only |
| `case/select_cells.py` | No wall-layer zones; floor sun patch faces; surface lists for the radiant flux |
| `case/write_case.py` | Patches `extwall_*`, `glass_*`, `sun_*`; BCs above; `wallHeatFlux` function object; radiant share as `fixedGradient`/`externalWallHeatFluxTemperature` `mode flux` on surfaces |
| `case/summarise_results.py` | Energy check uses reported wall flux |
| `mean_radiant.py` | Surface temperatures from the CFD wall patches feed the per-point MRT in [06](06-comfort.md) |

## Tests

- `test_loads.py`: splits by kind; overrides; totals unchanged.
- `test_write_case.py`: patches and BCs for a room with one external wall and glazing.
- OpenFOAM: sealed box with one external wall at 33 °C outside reaches the analytic exhaust
  temperature (supply heat removed = internal + U·A·(T_out − T_in)) within 2 %.
- Office: wall-side air warmer than mid-room on the design day; energy balance within 1 %.
