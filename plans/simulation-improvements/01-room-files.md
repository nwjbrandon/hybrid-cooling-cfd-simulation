# 1. Room files: YAML, templates, scenarios and a live 3D editor

This part makes rooms quick to build and vary. A room is a short YAML file that can start from a
template, place repeated objects with patterns, and carry named scenarios. The page shows it in 3D
as you type, and an editor on the page writes the same YAML back. The first half switches the
format to YAML; the second half (from **Building rooms quickly**) adds templates, patterns,
scenarios and the editor (C79 to C85 in the README).

Rooms are JSON today (`rooms/*.json`, read by `simulation/rooms.py`, uploaded and downloaded on
the page). JSON is hard to write by hand: every coordinate takes eight lines, and there are no
comments, so the basis of an assumed value can't sit next to it. Every room in
[07](07-facilities.md) and every terminal file in [08](08-terminal.md) will be written by hand,
so this part comes first.

**Why this changes:** C1 and C79 to C85 in the [README](README.md#changes-and-the-findings-behind-them).

## The format

The lounge, as YAML:

```yaml
# yaml-language-server: $schema=room.schema.json
id: l-shaped-lounge
name: L-shaped lounge
description: >-
  An airline lounge wrapped round a service core, with a buffet in one wing,
  sofas in the other, and two bladeless fans where the wings meet. Invented for the demo.
footprint: [[0, 0], [14, 0], [14, 5], [8, 5], [8, 10], [0, 10]]
height_m: 3.2
supplies:
  - {name: "Diffuser, sofa wing",   centre: [4, 7.5, 3.2], size: [0.6, 0.6, 0], flow_m3_h: 1500, temperature_c: 15}
  - {name: "Diffuser, buffet wing", centre: [11, 2.5, 3.2], size: [0.6, 0.6, 0], flow_m3_h: 1800, temperature_c: 15}
returns:
  - {name: "Return grille, core", centre: [8, 7.5, 2.9], size: [0, 1.2, 0.4]}
fans:
  - name: Bladeless fan, corner
    kind: bladeless
    centre: [6.5, 4, 2.8]
    diameter_m: 0.3
    flow_m3_h: 1000        # kept for the instant estimate and old runs
    speeds:                # added in PR 5 (part 04); thrust calibrated from a measured centreline speed
      - {name: high, thrust_n: 1.1, swirl_n: 0, flow_m3_h: 1000, power_w: 40}
    direction: [0, 0, -1]
    power_w: 40
external_walls:
  - {edge: 0, u_value: 0.5, window_fraction: 0.6, window_u_value: 2.2, solar_w: 2500}
outdoor_c: 33   # Singapore design day
```

New fields from later parts (`thrust_n`, `kind`, `effective_area_m2`, `openings`, `ducts`, ...)
are added to the Pydantic models in `room.py`. The YAML file is only the way they are written.

## The change

| File | Change |
| --- | --- |
| `pyproject.toml` | Add `ruamel.yaml` (one YAML library for loading with positions, alias refusal and comment-preserving round trip) |
| `simulation/rooms.py` | Read `*.yaml` and `*.yml` (and `*.json` while old files exist) with `ruamel.yaml` in safe mode, with a loader subclass that **rejects anchors and aliases** and records line and column per node (uploads are untrusted; aliases allow memory-exhausting files). Cap file size (1 MB). Validation stays in `Room.model_validate` |
| `simulation/room_schema.py` (new) | `write_schema()`: `rooms/room.schema.json` from `Room.model_json_schema()` |
| `rooms/*.yaml` | The five rooms, converted, with comments giving each assumed value's basis (from [the first plan's 05-validation.md](../hybrid-cooling-simulation/05-validation.md) and the descriptions). JSON files deleted |
| `rooms/room.schema.json` (new) | JSON Schema; the `# yaml-language-server` line gives completion and errors in VS Code's YAML extension |
| `scripts/rooms_to_yaml.py` (new, one-off) | Converts a room JSON to YAML with flow-style coordinate lists |
| `main.py` | `POST /api/rooms/check` accepts a YAML or JSON body (`text/yaml`, `application/json`); `GET /api/rooms/{id}.yaml` returns the YAML |
| `index.html` | Upload accepts `.yaml,.yml,.json`, sends the file text to the server to parse (no YAML library on the page). **Download room** saves YAML |
| `simulation/runs.py` | Writes `room.yaml` next to `request.json` in new run folders, for people to read. `request.json` stays JSON, so old runs are untouched ([11](11-replay.md)) |

Terminal files ([08](08-terminal.md)), named scenarios and sweeps ([09](09-design-tools.md)) use
the same loader and their own schemas.

## Building rooms quickly

Writing every diffuser, desk and person by hand doesn't scale past a meeting room. Four
features make a new room or variant a few lines long. All of them are resolved by the loader into
an ordinary `Room`, so the solver, the replay and saved runs never see templates or patterns
(a run stores the resolved room).

### Templates: `extends`

A room can start from another room or a starter template and change only what differs:

```yaml
extends: templates/open-office.yaml      # 12 × 8 × 3 m, one diffuser per 9 m², desks, lights
id: level-7-east
name: Level 7, east wing
footprint: [[0, 0], [18, 0], [18, 10], [0, 10]]
remove: [fans]                           # drop a list from the template
```

- Merge rule: maps merge key by key; a list is replaced unless written as `add:` (append) or
  `remove:` (delete by name); `null` deletes a key.
- Templates can extend templates (depth limit 5, cycles rejected).
- Starter templates in `rooms/templates/`: meeting room, open office, classroom, lecture theatre,
  gate holdroom, departure hall, data hall, aircraft cabin section ([14](14-aircraft.md)), city
  bus, MRT car, intercity car and passenger car ([15](15-vehicles.md)).

### Patterns: repeated objects

Rooms are full of repeats. Any list (supplies, returns, fans, obstacles, people, heat sources,
openings) accepts a pattern item that expands to many:

```yaml
supplies:
  - pattern: {grid: [4, 2], spacing: [3, 4], origin: [1.5, 2, 3]}   # 8 diffusers
    item: {model: price-scd-600, flow_m3_h: 350}
obstacles:
  - pattern: {grid: [3, 2], spacing: [3.2, 3.5], origin: [2, 1.5, 0]}
    item: {component: desk-cluster-4}      # desks + 4 seated people + 4 PCs
people:
  - pattern: {rows: 12, seats_per_row: 6, row_pitch: 0.8, seat_pitch: 0.5, origin: [2, 1, 0], aisle_after: 3}
    item: {posture: seated, model: bodies}
```

Pattern kinds: `grid` (nx × ny with spacing), `line` (n along a direction), `rows` (seating with
aisles), `along_wall` (n evenly spaced on a footprint edge, for grilles and windows), and
`fill` (as many as fit at a density, for crowds and diffusers per m²). Each expanded item gets a
name with its index (`Diffuser 1-3`), so it can be overridden or removed by name.

### Components: reusable groups

`library/components/*.yaml` defines groups placed as one item: a desk cluster (table, chairs as
obstacles, people, PCs), a check-in island (counter, belt motor heat, queue zone), a gate seating
block, a server rack row, a baggage carousel. Components use the equipment library
([07](07-facilities.md)) for diffusers and fans, so a room names real models rather than numbers.

### Variables and expressions

```yaml
vars: {width: 18, depth: 10, height: 3, diffuser_flow: 350}
footprint: [[0, 0], ["${width}", 0], ["${width}", "${depth}"], [0, "${depth}"]]
height_m: ${height}
```

Expressions allow numbers, `vars`, `+ - * /`, parentheses and `min`, `max`, `round`. They are
parsed with a small grammar, never `eval`, so a shared room file can't run code.

### Scenarios in the room file

Named scenarios sit next to the room they belong to, each a set of overrides on the default
scenario, and optionally on the room itself (for layout what-ifs):

```yaml
scenario:                     # the default, as today (every field of today's Scenario)
  supply_flow_m3_h: 2780
  supply_c: 15
  fans_on: 4
  fan_flow_m3_h: 1200
  people: 24
  lights_w: 829
  equipment_w: 0
  outdoor_c: 33
scenarios:
  reduced-supply: {supply_flow_m3_h: 1800}
  fan-first:      {target_room_c: 26.5, fans_on: 4}    # supply temperature solved for 26.5 °C, see 09
  no-fans:        {fans_on: 0}
  peak:           {people: 36, outdoor_c: 35}
  door-open:      {room: {openings: {set: {Main door: {state: open}}}}}
  rearranged:     {room: {obstacles: {remove: [Desk cluster 2-1]}}}
```

The page lists them in a **Scenario** picker; **Run all scenarios** queues one run per scenario
(each a normal run with its own replay); a scenario matrix (`matrix: {supply_flow_m3_h:
[1800, 2200, 2780], fans_on: [0, 4]}`) expands to every combination, as a sweep
([09](09-design-tools.md)).

## Live 3D preview and checks while editing

- **YAML pane on the page.** A code editor (CodeMirror 6 from a CDN, YAML mode) beside the 3D
  view. On each pause in typing, the page sends the text to `POST /api/rooms/resolve`; the server
  resolves templates, patterns and expressions, validates, and returns the resolved room, the
  instant estimate and any errors with **line and column**. The 3D view, the estimate and the
  mesh-size estimate update; errors are underlined in the editor.
- **Checks beyond the schema**, as warnings: objects outside the footprint or overlapping walls;
  diffusers closer than 0.5 m; people inside obstacles; supply and return flows unbalanced; a
  return missing; cells per preset over the budget; an opening on an internal wall.
- **CLI for the same**: `python -m simulation.rooms check rooms/x.yaml` (errors and warnings),
  `... resolve rooms/x.yaml` (prints the resolved room), `... render rooms/x.yaml -o x.png`
  (a top view and an isometric view, for reviews and PRs).
- VS Code users get completion and errors from the JSON Schema, which now also covers `extends`,
  `pattern`, `vars` and `scenarios`.

## 3D room editor on the page

For people who'd rather not type YAML ([07](07-facilities.md) lists it; this is the design):

1. **Draw the footprint** on the top view (click corners; snap to 0.1 m and to right angles);
   set the height.
2. **Place items** from a palette (diffusers and fans from the equipment library, components,
   people groups, heat sources, openings) by dragging onto the top view or the 3D view; move with
   arrow keys or drag handles; set properties in a side panel.
3. **Patterns from the editor**: select an item, choose "repeat as grid / line / rows".
4. **Round trip to YAML**: every edit updates the YAML pane, and edits in the pane update the
   view. The YAML is written with `ruamel.yaml` on the server, which keeps comments, key order and
   the `extends`/`pattern` structure, so hand-written files survive editor changes.
5. **Undo/redo**, and **Save** (download the YAML, or save to the library in the container,
   where the server allows writes to `rooms/` only).

## The change (building rooms quickly)

| File | Change |
| --- | --- |
| `simulation/room_source.py` (new) | Load with templates, merge rules, patterns, components, vars and expressions; returns the resolved `Room`, the scenarios and a source map (resolved item → file, line) for error messages |
| `simulation/patterns.py` (new) | `grid`, `line`, `rows`, `along_wall`, `fill` expansions |
| `simulation/expressions.py` (new) | Safe arithmetic over `vars` (a small parser; no `eval`) |
| `simulation/room_checks.py` (new) | The warnings above |
| `simulation/rooms.py` | Library loads through `room_source`; CLI `check`, `resolve`, `render` |
| `rooms/templates/`, `library/components/` (new) | Starter templates and components |
| `simulation/room.py` | `Scenario` gains overrides; `NamedScenario`; room-level overrides |
| `main.py` | `POST /api/rooms/resolve` (text in; resolved room, scenarios, estimate, errors with positions out); `POST /api/rooms/save` (library only, name checked) |
| `index.html` | YAML pane (CodeMirror), live 3D update, scenario picker, **Run all scenarios**, the editor (footprint drawing, palette, drag, properties, patterns, undo) |
| `simulation/runs.py` | Runs store the resolved room plus the source YAML and the scenario name |

## Tests

- `tests/test_room_source.py`: `extends` merge rules (map merge, list replace, `add`, `remove`,
  `null`); cycles and depth limit rejected; patterns expand to the right count and positions;
  names indexed; components expand; expressions evaluate, and anything that isn't arithmetic is
  rejected; errors carry the right line and column.
- `tests/test_room_checks.py`: each warning from a small fixture.
- `tests/test_main.py`: `/api/rooms/resolve` returns the estimate and positioned errors;
  `/api/rooms/save` refuses paths outside `rooms/`.
- Round trip: load a commented YAML, apply an editor change, write back; comments and
  `pattern` blocks unchanged.
- By hand (checklist in [11](11-replay.md)): typing a change in the pane moves the object in the 3D view; **Run all scenarios**
  queues one run per scenario.
- `tests/test_rooms.py`: each library YAML loads to the same `Room` as its old JSON (the JSON
  kept as a test fixture); `.yml` and `.json` still load; a file with an alias, a `!!python`
  tag, or over 1 MB is rejected with a message naming the file.
- `tests/test_room_schema.py`: the checked-in schema equals `Room.model_json_schema()`, so it
  can't go stale.
- `tests/test_main.py`: upload as YAML and as JSON; download as YAML round-trips.

## Docs

`README.md`: **Use the page** says room files are YAML and shows the editor tip.
`how-it-works.md`: "A room file describes what is fixed" links to an example YAML.
