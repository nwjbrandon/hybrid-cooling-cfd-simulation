# 3. Web app

`resources/simulation/main.py` is a FastAPI app on port 8090. It serves the page and the API, and
starts runs as subprocesses. There is no login: it only listens on localhost or behind the SSM
port forward (decision 11).

## Routes

| Method | Path | Does |
| --- | --- | --- |
| `GET` | `/` | `index.html` |
| `GET` | `/scenes` | The names and contents of `scenes/*.json` |
| `POST` | `/estimate` | Body `RoomScene` → `RoomEstimate` ([01](01-comfort-model.md)) |
| `POST` | `/runs` | Body `RoomScene` → 202 with `{id}`. Queued if a run is going (decision 3) |
| `GET` | `/runs` | All runs, newest first: id, scene name, mesh, status, summary |
| `GET` | `/runs/{id}` | Status and summary |
| `GET` | `/runs/{id}/slices` | `slices.json.gz`, served with `Content-Encoding: gzip` |
| `DELETE` | `/runs/{id}` | Stops the subprocess if running, then deletes the folder |

`simulation/runs.py` holds the run folders:

- `create_run(scene) -> str` makes `runs/<id>/` with `scene.json` and `status.json`.
- `list_runs()`, `read_run(id)` and `delete_run(id)` do as named.

A single in-process queue starts the next run when one finishes. If the app restarts, any run left
in a running state is marked `failed` with "interrupted".

## Page

`index.html` is one file. It loads three.js and ECharts from a CDN at pinned versions, the same
major versions as `apps/main`, and needs no build step (decision 10).

The ASCII wireframes below show the layout. [mockup.html](mockup.html) shows the same two layouts
in a browser, with working field and height buttons over an invented slice.

### Desktop (≥ 900 px)

```text
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ Hybrid cooling simulation            Scene: [ Reference room ▾ ]   Mesh: (●coarse)(○fine)│
├───────────────────────────┬──────────────────────────────────────────────────────────┤
│ SCENARIO                  │  Field: (●Temperature)(○Air speed)(○PMV)(○PMV adjusted)  │
│ Supply air                │  Height: [0.6] [1.2●] [1.8] [2.5] m                      │
│  Flow   [ 2780 ] m³/h     │ ┌──────────────────────────────────────────────────────┐ │
│  Temp   [   15 ] °C       │ │  3D room box (three.js, orbit)                       │ │
│ Fans    [ 4 ] on  [■]     │ │  coloured slice plane at 1.2 m                       │ │
│  Flow each [ 1200 ] m³/h  │ │  ◇ diffuser  ◎ fans  ▪ people  ▭ tables              │ │
│ People  [ 24 ]            │ │                                                      │ │
│ Lights  [ 823 ] W         │ └──────────────────────────────────────────────────────┘ │
│ Outdoor [ 33 ] °C  RH[60]%│  15°C ■■■■■■■■■■■■■■■■■■■■■ 26°C                        │
│ Clothing [0.5] clo        │ ┌────────────┬────────────┬────────────┬───────────────┐ │
│───────────────────────────│ │ Mean 19.4°C│ Max 1.08m/s│ PMV −0.6   │ ±0.5: 41% area│ │
│ INSTANT ESTIMATE          │ └────────────┴────────────┴────────────┴───────────────┘ │
│  Room ≈ 18.6 °C           │  RUNS                                                    │
│  PMV −0.9 still / −1.2 fan│  ● Reference, fine       done   31 min   [View] [✕]      │
│  Spare capacity 6.9 kW    │  ◌ Supply 1800, coarse   solving 62%     [Stop]          │
│  "Cool, supply could be   │  ◌ Fans off, coarse      queued                          │
│   reduced"                │                                                          │
│ [ Run CFD ]               │                                                          │
└───────────────────────────┴──────────────────────────────────────────────────────────┘
```

### Mobile (< 900 px)

```text
┌────────────────────────────┐
│ Hybrid cooling simulation  │
│ [ Reference room ▾ ]       │
├────────────────────────────┤
│ (Temp)(Speed)(PMV)(PMV adj)│
│ 0.6  [1.2]  1.8  2.5 m     │
│ ┌────────────────────────┐ │
│ │ ECharts heatmap of the │ │
│ │ 1.2 m slice, top view  │ │
│ │ ◇ ◎ ▪ markers          │ │
│ └────────────────────────┘ │
│ 15°C ■■■■■■■■■■■■■ 26°C    │
│ ┌──────────┬─────────────┐ │
│ │Mean 19.4 │ Max 1.08 m/s│ │
│ │PMV −0.6  │ ±0.5: 41%   │ │
│ └──────────┴─────────────┘ │
│ Estimate 18.6 °C · PMV −0.9│
│ RUNS                       │
│ ● Reference fine ✓ [View]  │
│ ◌ Supply 1800  62% [Stop]  │
├────────────────────────────┤
│ [ Scenario ]   [ Run CFD ] │  ← pinned; Scenario opens a bottom sheet
└────────────────────────────┘
```

### Responsive rules

- **At 900 px and up:** a 320 px form column, and the viewer fills the rest.
- **Below 900 px:**
  - The viewer becomes the 2D ECharts heatmap (top view, device markers), since three.js orbit is
    awkward on a phone.
  - The form moves into a bottom sheet.
  - **Scenario** and **Run CFD** pin to the bottom.
  - The summary cards become a 2 × 2 grid.
- **Width:** no horizontal scroll at 360 px.

### Behaviour

- **Scene picker:** picking a scene fills the form, and editing a field moves the picker to
  "Custom". The form edits counts and totals only. People, lights and fans keep the scene's layout,
  spread evenly when their count changes. A drag-and-drop layout editor is not in this demo.
- **Instant estimate:** recalculates 300 ms after the last change.
- **Run list:** polls `/runs` every 5 s while any run is queued or running.
- **Viewing a run:** shows its slices, and the form shows that run's scene read-only, with a "Copy
  to form" button.
- **Colour scales:**
  - Temperature: 15 to 30°C, sequential.
  - Speed: 0 to 2 m/s, sequential.
  - PMV: −3 to +3, diverging around 0, with the ±0.5 and ±1 bands marked.

### States

| State | What shows |
| --- | --- |
| No runs | Viewer: "Run CFD to see the airflow. The estimate on the left updates as you edit." |
| Running | Row with stage and progress; viewer keeps the last viewed run |
| Failed | Row with the error's first line; **Log** opens `logs/` tail |
| Suspect | Warning chip when `converged` is false or `energy_balance_error_pct` is over 5% |
| Server down | Banner: "Can't reach the simulation server" |

## Tests

- `tests/test_main.py`, using FastAPI's `TestClient` with the run subprocess mocked:
  - Every route.
  - 422 on a bad scene.
  - A second run is queued behind the first.
  - Deleting a running run stops it.
  - An interrupted run reads as failed after a restart.
- `tests/test_runs.py`: create, list, read and delete in a temporary `runs/`.
- The page has no automated tests. The demo checklist in [06](06-rollout.md) covers it on desktop
  and a phone.
