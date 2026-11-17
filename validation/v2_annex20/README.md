# V2: IEA Annex 20 2D test case

Isothermal ceiling jet in a 9 × 3 × 3 m room (Nielsen 1990, IEA Annex 20). The
measurements are laser-Doppler mean and rms velocity in the symmetry plane of the
W/H = 1 model, from Aalborg University's CFD benchmark page
(https://en.build.aau.dk/web/cfd-benchmarks/two-dimensional-benchmark-test,
"592302 2D Benchmark Test Measurements New", taken from Nielsen's November 1990
specification). `measurements.csv` holds them as published:

| Line | Position | Meaning |
| --- | --- | --- |
| `x=H`, `x=2H` | y/H measured down from the ceiling | Vertical profiles 3 m and 6 m from the inlet wall |
| `y=h/2` | x/H | Along the jet, h/2 below the ceiling |
| `y=H-h/2` | x/H | Along the return flow, h/2 above the floor |

Velocities are u/u0 with u0 = 0.455 m/s. Run it with
`python -m simulation.validation v2_annex20 --mesh medium` in the container.
