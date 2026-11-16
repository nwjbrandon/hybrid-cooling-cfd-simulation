# 11. Keeping the replay working

Every run, old or new, must stay watchable step by step: the six-stage stepper (**Room and
loads**, **Grid**, **Air cells and sources**, **Mesh and openings**, **Solve**, **Comfort**), the
**Solve** slider and ▶ playback, **Follow the run** on a live run, and links that open a run at a
given step. No part is done until this holds. This is a requirement from the user, not a research
finding (C59 in the [README](README.md#changes-and-the-findings-behind-them)).

## What each part must do

| Part | Risk to replay | What keeps it working |
| --- | --- | --- |
| [01](01-room-files.md) YAML | Room format changes | `request.json` stays JSON; old runs untouched |
| [02](02-mesh-and-solver.md) Graded grid | Slices, snapshots and the grid overlay assume one cell size | Store grid lines (x, y, z arrays) in `mesh.json.gz` and `slices.json.gz`; probes still at slice cell centres; viewer draws varying cells |
| [02](02-mesh-and-solver.md) Convergence | New monitors, averaging phase | **Solve** chart shows monitors and the averaging window; snapshots during averaging show the running average |
| [03](03-heat-and-envelope.md) Envelope | Walls and sun become patches, not zones | **Air cells and sources** and **Mesh and openings** list them with watts |
| [04](04-devices.md) Devices | Momentum sources, boxes, cut-out fan bodies | Shown in **Air cells and sources** (source cells, removed cells) and **Mesh and openings** (patches with face counts) |
| [04](04-devices.md) Ducts | New calculation before meshing | Shown inside **Room and loads** (flow per diffuser), not a new stage, so six steps and old links stay valid |
| [05](05-people-and-openings.md) People, openings | Bodies cut out; opening patches; transient runs | Bodies in **Air cells and sources**; openings in **Mesh and openings**; transient runs snapshot by time instead of iteration (slider labelled in seconds) |
| [05](05-people-and-openings.md) / [06](06-comfort.md) New fields | CO₂, age, DR, MRT | Added to **Comfort**; CO₂ and age also probed so **Solve** can play them; old runs simply lack them and the field picker hides them |
| [08](08-terminal.md) Terminal | Drill-down boundaries from the network; level C is huge | **Room and loads** shows each opening's inflow and source; level C probes a capped, downsampled set and replays per space |
| [09](09-design-tools.md) Sweeps | Many runs | Each point is an ordinary run; the sweep page links to each replay |
| [14](14-aircraft.md) Aircraft | Cabin sections lie along x, not up z; gate runs are a series of snapshots | Slices for a cabin are cross-sections along the fuselage plus a plan at seated head height; a gate series replays as one run per snapshot, linked in time order |
| [15](15-vehicles.md) Vehicles | Door-cycle runs are transient; T_eq is per body segment, not per cell | Transient snapshots labelled in seconds with door state; **Comfort** shows T_eq per occupant as a table and colours each occupant block |
| [17](17-3d-replay.md) 3D replay | New volume files per snapshot; old runs have none | Old runs replay as today with 3D layers greyed; `format.json` version bump; volume files listed in `snapshots/index.json`; backfill only the final volume |
| [12](12-performance.md) Warm start, mapped fields | Run starts from another run's fields | **Solve** history starts at the mapped state and names the source run |

## Old requests must keep validating

`GET /api/runs/{id}` re-validates each old run's `request.json` against today's `Room` and
`Scenario` (`main.py`, `runs.py` `read_request`). So any model change can break old runs. Rules for
every PR:

1. New fields always have defaults that reproduce today's behaviour.
2. Enumerations (`Literal`s) only widen; nothing is renamed or removed (e.g. heat source `kind`
   stays `lights | equipment`, see [03](03-heat-and-envelope.md)).
3. If a breaking change is unavoidable, add a reader for the old shape keyed on `format.json`
   and keep it.
4. The replay fixtures below are re-validated by a test in every PR.

## Format versions

- Every run folder gets `format.json` with `{"version": N}`; runs without it are version 1
  (today's).
- `main.py` and `index.html` read every version ever written. Readers per file
  (`mesh.json.gz`, `slices.json.gz`, `snapshots/`, `history.json`, `summary.json`) convert old
  versions to the current shape on load (for example, a uniform `spacing` becomes three line
  arrays).
- A change that can't be read back is not allowed; add a converter instead.

## Probe budget

Snapshots must stay small for large rooms: at most 20,000 slice probe points per snapshot
(subsampled evenly across each slice when the slice has more), every air cell up to 250,000 for the volume
(downsampled or level-of-detail above, [17](17-3d-replay.md)), and at most 60 snapshots per run. Full
resolution is kept for the final **Comfort** step.

## Tests

- `tests/fixtures/runs/v1-office/` and `v1-meeting/`: run folders saved from today's `main`
  (`0d0e855`). **Recipe** (do this first in PR 1, before any code change):
  1. `docker compose up --build -d` on `0d0e855`; run the meeting room and the office on
     `coarse` from the page (or `docker compose exec simulation simulate meeting-room --mesh coarse`).
  2. Copy each `runs/<id>/` to `tests/fixtures/runs/v1-<room>/`, keeping `request.json`,
     `status.json`, `summary.json`, `slices.json.gz`, `mesh.json.gz`, `history.json`,
     `snapshots/index.json` and three snapshots (first, middle, last); drop `case/` and logs.
  3. Keep each fixture under 2 MB; edit `snapshots/index.json` to list only the kept snapshots. `test_replay_compat.py` loads each through the current
  routes and checks all six stages respond with the expected shapes.
- OpenFOAM smoke test (extended): a new run produces mesh preview, history, monitors and
  snapshots for all six stages.
- By hand (there is no browser test harness; add Playwright only if the user asks): open a fixture
  run at each step by URL; this checklist also covers the page items in [01](01-room-files.md) and
  [09](09-design-tools.md).
- By hand at the end of each part: meeting room and office, **Watch**, step through all six
  stages, play **Solve** to the end.
