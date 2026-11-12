# 5. Validation and scenes

A demo is only convincing if its numbers hold up. These checks run before the demo is shown. Their
results go in the folder README's **Limits** section.

## Scenes

`resources/simulation/scenes/`:

| File | Change from the reference | Shows |
| --- | --- | --- |
| `reference_room.json` | none | The report's case |
| `reduced_supply.json` | Supply 1,800 m³/h | The report's recommendation: warmer, PMV nearer 0, energy saved |
| `fans_off.json` | Fans off | What the fans add to comfort |
| `peak_occupancy.json` | 36 people, outdoor 35°C | Headroom of the oversized supply |

The reference room uses the PDF's inputs: 2,780 m³/h at 15°C, 4 fans, 24 people, about 823 W of
lights and 33°C outdoors. The report doesn't give the other inputs, so the demo assumes them:

| Input | Assumed | Basis |
| --- | --- | --- |
| Room | 12 × 8 × 3 m | Estimated from the slide 5–6 images; refine if a drawing turns up |
| Diffuser and return | One 600 × 600 mm 4-way diffuser at the centre; one return near a wall | Typical office layout |
| Fan flow | 1,200 m³/h each, outlet at 2.5 m, pointing down | Typical small bladeless fan; matches the 5 m/s under the fans |
| External walls | One wall, U = 0.5 W/m²K, 30% glazing at U = 2.8 | Typical for Singapore commercial |
| RH, met, clo | 60%, 1.1 met seated office, 0.5 clo | ASHRAE 55 office defaults |

## Checks

1. **Energy balance (no CFD).** The estimate for the reference room is about 18 to 19°C with spare
   capacity. This matches README finding 2.
2. **Sealed box.** `test_tiny_room_solves` ([02](02-solver.md)): the exhaust is within 1% of the
   analytical value.
3. **Reference room against the report:**

   | Check | Report | Accept |
   | --- | --- | --- |
   | Occupied zone (0.6–1.8 m) | below 26°C | every cell below 26°C |
   | Max speed at 1.2 m | 1.08 m/s | 0.7 to 1.5 m/s (fan flow assumed) |
   | Min plain PMV at 1.2 m | −0.99 | −1.4 to −0.6 |
   | CFD energy balance | n/a | within 5% of the scene's gains |

4. **Mesh.** Run the reference room at `coarse` and `fine`. Report the change in mean temperature
   and PMV at 1.2 m. If `coarse` is more than 5% off `fine`, say so on the page next to the
   preset.
5. **What-ifs move the right way.** Reduced supply is warmer with PMV nearer 0. Fans off has
   higher PMV. Peak occupancy is warmer.
6. **Runtime.** Record the `coarse` and `fine` runtimes on the laptop and on `c7i.4xlarge` in
   [02](02-solver.md) and the folder README.

The adjusted PMV is expected to come out lower than the report's plain PMV in the fan jets. The
demo shows both, side by side.
