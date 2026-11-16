# References

Sources read on 2026-11-17 for the [improvement plan](../plans/simulation-improvements/README.md).
Web pages are PDF snapshots from that date.

| File | Source | What it is | Used for |
| --- | --- | --- | --- |
| `megagenix-hybrid-cooling-cfd-simulation.pdf` | [megagenix.com.sg/…/hybrid-cooling-cfd-simulation](https://megagenix.com.sg/cfd-consulting/hybrid-cooling-cfd-simulation/) | The consultant's web page for the study this repo reproduces | Scope, objectives, deliverables, results |
| `megagenix-hybrid-cooling-report.pdf` | [HYBRID-COOLING-CFD-SIMULATION.pdf](https://megagenix.com.sg/wp-content/uploads/2025/01/HYBRID-COOLING-CFD-SIMULATION.pdf), linked from the page | The 24-slide study report: inputs, 1.3 M-cell mesh, planes at 0.6/1.2/1.8/2.5 m | Reference inputs and acceptance numbers |
| `arxiv-2504.21243v2.pdf` | [arXiv 2504.21243v2](https://arxiv.org/html/2504.21243v2) | Bian, Schmidt, Shi: operator learning for ventilation control from CFD of a real classroom (BEAR-CFD) | Surrogate model, control optimisation, k-ω SST, CO₂ transport, vent angles |
| `arxiv-2310.05557.pdf` | [arXiv 2310.05557](https://arxiv.org/pdf/2310.05557) | Takken, Wille: speeding up CFD by solving well-behaved regions with a 1D model | 1D duct network coupled to room CFD; warm starts |
| `broadtech-hvac-simulation.pdf` | [broadtechengineering.com/hvac-simulation](https://broadtechengineering.com/hvac-simulation/) | Consultant page: HVAC CFD services and case studies | Local refinement, diffuser types and angles, stratification, RNG k-ε + wall functions, test-bench validation |
| `medium-cfd-airflow-hvac-ducting.pdf` | [Medium: CFD simulation of airflow distribution inside HVAC ducting](https://medium.com/@riqy.sci/cfd-simulation-of-airflow-distribution-inside-hvac-ducting-67ed91942aa4) | Duct CFD: 270 m³/h over 4 outlets; the first outlet gets 12% instead of 25% | Unequal diffuser flows, duct pressure drop, outlet velocity checks |

The NUS train-cabin article (nusit.nus.edu.sg) was read but not kept.

## Papers from the literature reviews

Open-access PDFs saved by the reviews behind the plan, one folder per topic. Each is cited with its
key in the plan's [References](../plans/simulation-improvements/README.md#references).

| Folder | Topic |
| --- | --- |
| `papers/numerics/` | Turbulence models, verification and validation, GCI, benchmarks, radiant fractions |
| `papers/devices/` | Diffuser models (momentum, box), ceiling fan CFD and measurements |
| `papers/comfort/` | Elevated air speed, tropical comfort, SolarCal, CFD comfort |
| `papers/people-openings/` | Manikins, CO₂ rates, doorway exchange, multizone–CFD coupling, airport terminal |
| `papers/industry/` | Commercial tool fact sheets, data-centre CFD calibration |
| `papers/recent/` | 2022–2026 papers, mostly arXiv: validation, door jets, GPU LES, surrogates |
| `papers/aircraft/` | Aircraft cabin CFD, mockup benchmarks, cabin pull-down and ground cooling |
| `papers/vehicles/` | Car, bus and train cabins: comfort models, solar, door cycles, aerosol, surrogates |

Papers that couldn't be downloaded automatically are listed in the plan's
[progress](../plans/simulation-improvements/progress.md#to-get-by-hand) with where to save them.
