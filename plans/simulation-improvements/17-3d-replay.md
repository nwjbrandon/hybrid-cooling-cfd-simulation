# 17. True 3D replay

Today the replay plays in the 3D view, but the field is one flat coloured slice inside the room:
during a run the solver only records values at the cells of the four horizontal slices and the
vertical section (`simulation/case/snapshots.py`, `slice_layers.layer_cells`). This part records
the **whole room's air** (every air cell, for normal rooms) at every snapshot and adds 3D layers to the viewer: several
slices at once, temperature surfaces, airflow lines and moving particles, and a point cloud, all
playing through the run.

**Why this changes:** C111 to C117 in the [README](README.md#changes-and-the-findings-behind-them).
Asked for by the user.

## What you see

In the 3D view, a **Layers** panel turns these on and off; all of them follow the snapshot slider,
▶ playback and **Follow the run**, in the **Solve** and **Comfort** steps:

| Layer | Shows | Controls |
| --- | --- | --- |
| Slices | Several horizontal slices plus the section at once, as today's slice but stacked | Which heights; opacity |
| Surface | A surface of constant value, e.g. where the air is 26 °C, or where speed is 0.5 m/s; watch the cool zone grow as the run settles | Field; value slider; opacity; colour inside/outside |
| Flow | Streamlines from every diffuser, fan and open door, coloured by speed or temperature | Seeds per device; line count; colour field |
| Particles | Particles released from the same seeds, moving with the air (animated even when the slider is paused) | Count; speed ×; trail length |
| Points | The sampled air as coloured points, with a threshold filter (e.g. only cells above 25 °C) | Field; range filter; point size |
| Clip | A movable plane that cuts all layers, to look inside | Axis; position |

Plus **camera presets** (iso, top, along the section, from a seat), **Export video** of the playback
(WebM, from the canvas with `MediaRecorder`, for reports and sharing), and a link that keeps the
layers and camera in the URL, like today's view and step.

Wireframe W11 in [16](16-wireframes.md).

## What gets recorded

**Full resolution by default.** The structured grid (uniform today, graded after
[02](02-mesh-and-solver.md)) already gives every air cell an (i, j, k) position, so the replay can
record **every air cell's centre**, not a sample. A second `probes` function object (`volume`)
next to today's `slices` one records them at each snapshot. Marching cubes and streamline
integration work directly on the rectilinear (i, j, k) grid, so nothing is resampled.

Downsampling is only a fallback for rooms too big to stream to a browser:

| Air cells in the run | What is recorded per snapshot | Example |
| --- | --- | --- |
| ≤ 250,000 (`full_limit`) | **Every air cell** | Every library room on coarse and medium; the office on fine (~300 k after grading is close: raise the limit or use the option below) |
| > 250,000 | Every n-th cell along each axis (n = 2, 3, … until under the limit); the solids mask is kept at full resolution for drawing | Departure hall on `facility` |
| Any size, with **Full 3D recording** on | Every air cell written to disk; the browser gets a level-of-detail version and loads full-resolution blocks for the region in view | Fine office, halls, cabins when needed |

Sizes, so the choice is clear (T plus three velocity components, float16, before gzip):

| Run | Air cells | Per snapshot | 60 snapshots |
| --- | --- | --- | --- |
| Meeting room, coarse | 4 k | 35 KB | 2 MB |
| Office, medium | 84 k | 0.7 MB | 40 MB |
| Office, fine (graded) | ~300 k | 2.4 MB | 145 MB |
| Departure hall, facility | ~2 M | 16 MB | ~1 GB |
| Whole terminal (level C) | 50–200 M | 0.4–1.6 GB | not practical per snapshot: final result only, plus downsampled snapshots |

So full resolution costs little for normal rooms. The limits come from the browser (memory and
the time to mesh a surface per snapshot), not from the solver. `full_limit` and the snapshot count
are settings in `.env`, and **Full 3D recording** is a checkbox next to **Run CFD**. Adding CO₂ and
age of air adds two more values per cell.

**Full 3D recording** (for big runs): the solver writes T and U for all cells at each snapshot
(the probes function object, or `writeObjects` for very large runs, in binary). After the run, a
post-processing step builds a level-of-detail pyramid per snapshot (full, ½, ¼ … per axis, in
blocks of 32³ cells). The page loads the coarsest level first and then the full-resolution blocks
for what's on screen as you zoom, so a departure hall plays smoothly and is still exact up close.
This is the tiling approach of [07](07-facilities.md) applied to volumes.

The final **Comfort** result is always recorded at full resolution, from the final fields.

**Binary format.** A small header (format version, grid lines or (i, j, k) stride, counts, field names,
iteration or time) followed by a solid mask and float16 arrays. `snapshots/index.json` lists both
slice and volume files per snapshot. JSON stays for everything else. The run's `format.json`
version goes up by one ([11](11-replay.md)).

**Large spaces.** Departure halls either downsample or use Full 3D recording with level of
detail; whole-terminal runs (level C, [08](08-terminal.md)) record per space, and the viewer loads
only the spaces on screen.

## How the page draws it

All in the browser with three.js, which the page already uses (no build step; extra modules from a
CDN at a pinned version):

| Layer | Method |
| --- | --- |
| Slices | Today's slice textures, drawn several at once |
| Surface | Marching cubes on the rectilinear (i, j, k) grid, computed in a Web Worker per snapshot (a small, pinned isosurface library from jsDelivr, or ~150 lines in-house) |
| Flow | Streamlines integrated through trilinear interpolation of U on the (i, j, k) grid (2nd-order Runge–Kutta), seeded on each supply face, fan disc and open door; drawn as `LineSegments` |
| Particles | Same interpolation, advanced each frame; `InstancedMesh` or `Points` |
| Points | `Points` with a colour attribute and a range filter in the shader |
| Clip | three.js clipping planes on all layers |

Between snapshots the layers swap; streamlines and the surface are recomputed in the worker so the
page stays responsive. Target: 30 frames per second with all layers on for the office on a laptop.
On phones, 3D replay offers Slices, Surface and Points only (no particles), and the default view
stays Top.

## Old runs

Runs made before this part have no volume files. Their replay works exactly as today: the 3D view
shows the slice, and the new layers are greyed out with "this run was recorded before 3D replay".
If an old run still has its `case/` folder, `python -m simulation.case.backfill_volume <run-id>`
writes the **final** `volume.bin.gz` from the last fields, so **Comfort** gains the 3D layers; the
**Solve** snapshots can't be backfilled (nothing was recorded between).

## The change

| File | Change |
| --- | --- |
| `simulation/case/volume_points.py` (new) | `volume_points(plan, full_limit)`: every air cell centre, or every n-th cell per axis above the limit; solids mask |
| `simulation/case/volume_lod.py` (new) | Level-of-detail pyramid in 32³ blocks for Full 3D recording |
| `simulation/case/write_case.py` | Second `probes` function object `volume`, same write interval as `slices` |
| `simulation/case/snapshots.py` | Parse the `volume` probe rows; write `snapshots/<it>.vol.bin.gz`; list them in `index.json` |
| `simulation/case/volume_file.py` (new) | Write and read the binary format (header, mask, float16 arrays) |
| `simulation/case/summarise_results.py` | Final result at full resolution from the final fields → `volume.bin.gz` |
| `simulation/case/backfill_volume.py` (new) | CLI for old runs with `case/` kept |
| `main.py` | `GET /api/runs/{id}/snapshots/{it}/volume` and `GET /api/runs/{id}/volume` (binary, `application/octet-stream`, gzip), with `?level=` and `?block=` for level of detail |
| `index.html` | Layers panel; worker for marching cubes and streamlines; particles; points; clip plane; camera presets; video export; URL state; greyed layers for old runs |
| `simulation/runs.py` | `format.json` version bump |

## Tests

- `test_volume_points.py`: every air cell recorded below `full_limit` (office medium: all 84 k);
  above it, every n-th cell with n the smallest that fits; no points in obstacles; cabins extruded
  along x work.
- `test_volume_lod.py`: each level halves the cells per axis; blocks reassemble to the full field.
- `test_volume_file.py`: write/read round trip; float16 error within 0.01 K for 15–35 °C; header
  version checked.
- `test_snapshots.py`: volume probe rows parsed (scalar and vector) into the right (i, j, k) slots.
- `test_main.py`: the two routes return the binary with the right headers; 404 for old runs.
- OpenFOAM smoke test: a run writes volume snapshots and a final volume.
- Replay compatibility ([11](11-replay.md)): the v1 fixtures still replay, with 3D layers greyed.
- By hand: office run, 3D view, turn on each layer, play **Solve** to the end, export a video;
  check 30 fps with all layers on.
