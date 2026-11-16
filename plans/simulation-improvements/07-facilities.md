# 7. Facilities: bigger rooms, an equipment library, and plan import

The library tops out at the 30 × 15 × 4.5 m gate holdroom (about 2,000 m³, 129 k cells). A
departure hall is closer to 150 × 60 × 18 m (about 160,000 m³), 80 times the volume. On today's
uniform 25 cm grid that would be over 10 M cells, so this part depends on the graded grid
([02](02-mesh-and-solver.md)). Published terminal studies used about 3 M cells with local
refinement at jets and diffusers [Liu09].

**Why this changes:** C38 to C44, C81 and C85 in the [README](README.md#changes-and-the-findings-behind-them).

## New library rooms

Each is invented but built from typical published layouts and loads, with its basis in comments
in the YAML file ([01](01-room-files.md)).

| Room | Size (approx.) | What it shows | Depends on |
| --- | --- | --- | --- |
| Open-plan office floor | 50 × 30 × 3.2 m | Many diffusers on one duct; uneven duct split | [04](04-devices.md) ducts |
| Lecture theatre | 25 × 20 × 8 m, raked seating | Under-seat displacement; CO₂ (like the classroom paper [BIAN25]) | [04](04-devices.md), [05](05-people-and-openings.md) |
| Data hall (air side only) | 30 × 20 × 4 m, hot/cold aisles | Racks as heat with their own fans; perforated floor tiles; containment | [04](04-devices.md) tiles |
| Baggage reclaim hall | 80 × 40 × 8 m | Carousel motors as heat; HVLS fans | [04](04-devices.md) HVLS |
| Airport check-in zone | 60 × 30 × 12 m | Displacement from island bases; queues as crowds (1.0–1.8 m²/pax [IATA-ADRM]) | [05](05-people-and-openings.md) crowds |
| Airport departure hall | 150 × 60 × 18 m, glazed façade, skylights | Stratified cooling: long-throw nozzles at 4–6 m cool the occupied zone only, warm air left under the roof [Gowreesunker13, Liu09] | All of the above |
| Train station concourse | 120 × 20 × 8 m, open ends | Openings to outdoors; WBGT/UTCI for semi-outdoor zones | [05](05-people-and-openings.md) openings |
| Shopping-mall atrium | 40 × 40 × 25 m, 4 levels | Multi-storey void; stack effect; warm air reaching upper levels | Levels (below) |

Mid-size rooms (office floor, lecture theatre, data hall) come first; the airport rooms follow
once [12](12-performance.md) has scaling numbers.

## Room model changes

| Change | File | Notes |
| --- | --- | --- |
| Supply kinds (nozzle, displacement, floor swirl, slot, tile) | `room.py`, `case/write_case.py` | Models in [04](04-devices.md) |
| Openings | `room.py` | [05](05-people-and-openings.md) |
| Levels and voids: slabs with holes, raked floors, extruded polygon obstacles (columns, islands) | `room.py`, `case/select_cells.py` | Polygons, not only boxes |
| Skylights and roof glazing | `room.py`, `case/write_case.py` | Sun patches on the floor ([03](03-heat-and-envelope.md)) |
| Crowds by density, named scenarios (peak departure bank, quiet night) | `room.py` | Named scenarios live in the YAML file |
| Several AHUs, each with supply temperature and duct network | `room.py`, `loads.py` | `systems:` list; supplies name their system |

## Equipment library

Commercial tools win partly on libraries of real equipment: Cadence lists about 14,000 items from
750+ makers, FloVENT's diffuser "SmartParts" use the Chen–Srebric momentum method from catalogue
data, Mitsubishi Electric's layout tool picks units by model number, and Big Ass Fans' SpecLab uses
lab-measured fan data [IND]. Copy the pattern, vendor-neutral:

- `library/diffusers/*.yaml`: kind, neck and face size, effective area A_k, throw at 0.75 / 0.5 /
  0.25 m/s terminal velocity against flow, spread, noise; from maker catalogues (Price, TROX,
  Halton publish throw tables).
- `library/fans/*.yaml`: kind, diameter, speeds, thrust or a measured centreline speed per speed
  setting, power.
- A room refers to a library item by `model:` and overrides as needed; `loads.py` resolves it.
- A test per diffuser checks the simulated isothermal throw against the catalogue throw.

## Getting big rooms in

Hand-writing a terminal is impractical, even in YAML.

1. **DXF plan import** (`simulation/import_dxf.py`, using `ezdxf`): footprint, walls, columns,
   openings and device symbols on named layers, plus a device list CSV (position, library model,
   flow). Writes a room YAML for review.
2. **Room editor on the page** (designed in [01](01-room-files.md)): draw the footprint, place
   devices, components, people and openings, repeat them as patterns; saves comment-preserving
   YAML.
3. **IFC later**: `IfcSpace` for rooms and `IfcAirTerminal` for diffusers, which carries type and
   flow (decision 8).

## Running facility-size rooms

1. **`facility` preset** ([02](02-mesh-and-solver.md)) with a cell budget; refuses to start above
   it with a message giving the estimated cells, time and cost.
2. **Bigger hardware** for one hall: `c7g.16xlarge` or `hpc7g.16xlarge`, started for the run and
   stopped after (decision 7). Target: one departure hall under 2 hours.
3. **Viewer at scale**: slices sent downsampled with full-resolution tiles on zoom; slice heights
   for tall spaces (1.1, 2.5, 5 m, mid-height, under the roof); a section at any position.
4. **Stratified results**: occupied-zone load and roof-space temperature reported separately,
   which is what stratified cooling is judged on.

## Tests

- `test_room.py`: polygons with holes, slabs, systems, library references.
- `test_import_dxf.py`: a small fixture DXF becomes the expected room.
- Library throw test (OpenFOAM, marked slow).
- Departure hall runs on `facility` within budget; energy balance within 1 %; occupied zone cooler
  than the roof space.
