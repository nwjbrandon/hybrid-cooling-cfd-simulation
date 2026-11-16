# 16. Wireframes

How the page will look once the plan is built. Each wireframe names the parts and PRs it comes
from. They extend today's single page (`index.html`): header with the room picker, scenario panel
on the left, viewer with the six-step stepper on the right, runs underneath. Existing element ids
(`roomPick`, `scenario`, `stepper`, `viewer`, `player`, `cards`, `chips`, `runList`) stay, so the
replay and links keep working ([11](11-replay.md)). Wireframes are layout and content, not styling;
the page keeps its current look, light and dark.

Legend: `[ ]` button, `( )` segmented choice, `▾` picker, `■` colour ramp, `▨` hatched (out of a
model's valid range), `●/◐/○` traffic light green/amber/red.

## W1. Main page, desktop (PRs 1–9)

```text
┌───────────────────────────────────────────────────────────────────────────────────────────────┐
│ Hybrid cooling simulation   Room [Office, Level 6 ▾]  Scenario [fan-first ▾]  [Edit room] [⇩ YAML]│
├──────────────────────────────┬────────────────────────────────────────────────────────────────┤
│ OFFICE, LEVEL 6              │ ① Room and loads ② Grid ③ Air cells ④ Mesh ⑤ Solve ⑥ Comfort ✓ │
│ 12 × 8 × 3 m · 4 fans · 24 p │ View (3D)(Top)(Section)   Height (0.6)(1.1●)(1.7)(2.5 above OZ) │
│──────────────────────────────│ Field (Temp)(Speed)(PMV ISO)(PMV ASHRAE●)(DR)(CO₂)(Age)(MRT)    │
│ SCENARIO  fan-first          │ ┌────────────────────────────────────────────────────────────┐ │
│  Target room  [26.5] °C      │ │  3D room, slice at 1.1 m coloured by ASHRAE PMV            │ │
│   → supply solved: 17.2 °C   │ │   ◇ diffuser (throw arrows)  ◎ fan (thrust, speed: high)   │ │
│  Supply flow [2780] m³/h     │ │   ▪ people (bodies)  ▭ desks  ▯ door (open)                │ │
│  Fans on [4]  speed (lo)(hi●)│ │   ▨ hatched cells: speed > 1 m/s, out of PMV's range       │ │
│  People [24]  clo [0.7]      │ │   ● ◐ ○ traffic light on each diffuser and fan            │ │
│  Lights [829] W  Outdoor [33]│ └────────────────────────────────────────────────────────────┘ │
│──────────────────────────────│  −1.5 ■■■■■■■■■■■■■■■■ +1.5   ▨ out of range 4 %               │
│ INSTANT ESTIMATE             │ ┌───────────┬───────────┬────────────┬────────────┬──────────┐ │
│  Room 26.5 °C  load 7.1 kW   │ │ Air 25.9°C│ Max 1.4m/s│ PMV −0.2   │ ±0.5: 92 % │ DR 8 %   │ │
│  Spare 1.2 kW  CO₂ 780 ppm   │ └───────────┴───────────┴────────────┴────────────┴──────────┘ │
│  ● Below 26 °C               │  Run quality: ✓ energy 0.6 %  ✓ mass 0.04 %  ✓ GCI 3.1 %       │
│  ● PMV ±0.5 (ASHRAE)         │  CHECKS  ● Occupied zone  ● 4/4 fans  ◐ Diffuser 1 (DR 22 %)   │
│  Mesh medium ≈ 82 k cells    │          ○ none   [Open report]                                 │
│ [ Run CFD ] [ Run all scen.] │  RUNS                                                           │
│                              │  ● fan-first · medium      done 6 min     [Watch] [Report]     │
│                              │  ◌ no-fans · medium        solving 41 %   [Watch] [Stop]       │
│                              │  ◌ reduced-supply · medium queued                               │
└──────────────────────────────┴────────────────────────────────────────────────────────────────┘
```

- **Scenario ▾** lists the named scenarios in the room file ([01](01-room-files.md)); **Run all
  scen.** queues one run per scenario.
- Field choices add PMV labelled by method, DR, CO₂, age of air and MRT ([06](06-comfort.md),
  [05](05-people-and-openings.md)). Heights follow ISO (0.1, 1.1, 1.7) plus the study's 0.6 and 2.5;
  2.5 is marked "above occupied zone" and shows no comfort share.
- **Run quality** chips and **Checks** come from [02](02-mesh-and-solver.md) and
  [09](09-design-tools.md).

## W2. Room builder: YAML with live 3D (PR 1b) and editor (PR 1c)

```text
┌───────────────────────────────────────────────────────────────────────────────────────────────┐
│ Edit room: level-7-east.yaml          [Undo] [Redo]   [Check]  [Save to library] [⇩ YAML] [✕] │
├──────────────────────────────────────────┬────────────────────────────────────────────────────┤
│  1  extends: templates/open-office.yaml  │ PALETTE: ◇ Diffuser ▾  ◎ Fan ▾  ▪ People  ▭ Desk 4│
│  2  id: level-7-east                     │          ▯ Door  ☀ Window  ⌂ Component ▾           │
│  3  vars: {width: 18, depth: 10}         │ ┌────────────────────────────────────────────────┐ │
│  4  footprint: [[0,0],["${width}",0],…]  │ │  3D / top view, updates as you type            │ │
│  5  supplies:                            │ │   ◇ ◇ ◇ ◇      ← grid pattern 4 × 2 (selected) │ │
│  6    - pattern: {grid: [4, 2],          │ │   ◇ ◇ ◇ ◇        drag handles, snap 0.1 m      │ │
│  7               spacing: [3, 4]}        │ │   ▭▪ ▭▪ ▭▪                                     │ │
│  8      item: {model: price-scd-600}     │ │   ▭▪ ▭▪ ▭▪     ▯ Main door                     │ │
│  9  people:                              │ └────────────────────────────────────────────────┘ │
│ 10    - {name: Team A, count: 30, …}     │ PROPERTIES  Diffuser 1-3  model price-scd-600 ▾    │
│ 11  scenarios:                           │   flow [350] m³/h  angle [0]°  [Repeat as grid ▾]  │
│ 12    no-fans: {fans_on: 0}              │────────────────────────────────────────────────────│
│ ~~ 13   door-open: {room: {openings: …   │ PROBLEMS                                           │
│    ^ line 13 col 9: unknown opening      │  ✕ 13:9  opening "Main dor" not found              │
│      "Main dor"                          │  ⚠ 10:5  people group overlaps "Desk cluster 2-1"  │
│                                          │  ⚠ —     supply 2,800 vs return 2,450 m³/h         │
│                                          │ ESTIMATE  Room 24.1 °C · medium ≈ 140 k cells      │
└──────────────────────────────────────────┴────────────────────────────────────────────────────┘
```

Edits on either side update the other; the YAML keeps comments, `extends` and `pattern` blocks
([01](01-room-files.md)).

## W3. Watching a run: Solve (PRs 3, 4, 12)

```text
┌────────────────────────────────────────────────────────────────────────────────────┐
│ ① ✓ 2s  ② ✓ 1s  ③ ✓ 3s  ④ ✓ 9s  ⑤ ● 4 min  ⑥ ○                                    │
│ ┌────────────────────────────────────────────────────────────────────────────────┐ │
│ │  Top view at 1.1 m, snapshot iteration 2,400 (temperature)                     │ │
│ └────────────────────────────────────────────────────────────────────────────────┘ │
│ [▶] ───────────────●────────────────  it 2,400 / 3,100     ☑ Follow the run        │
│ SETTLING                                                                            │
│  outlet T  ─────╮___________________          monitors (12) ≈≈≈≈≈≈≈≈≈≈≈             │
│  energy %  ╲___ 0.8 %                         ramp ▏ relax ↑ ▏ averaging ▕▔▔▔▔▔▕    │
│  ✓ mass 0.05 %   ✓ energy 0.8 %   ◐ monitors oscillate ±0.2 K → averaging 1,500 it  │
│  Warm start: mapped from run 2026-11-20-a (coarse)    Memory peak 1.9 GB / 8 GB     │
└────────────────────────────────────────────────────────────────────────────────────┘
```

## W4. Scenarios, sweeps and minimum supply (PR 9)

```text
┌────────────────────────────────────────────────────────────────────────────────────┐
│ SWEEP  office · supply flow × fans          [Find minimum supply] [Open report]    │
│                                                                                    │
│  % area PMV ±0.5        ● fans on   ○ fans off                                     │
│ 100 ┤            ●────●────●                                                       │
│  90 ┤ ─ ─ ─ ─ ─●─ ─ ─ ─ ─ ─ ─ ─ target                                             │
│  80 ┤       ●       ○────○                                                         │
│  60 ┤  ●  ○                                                                        │
│     └──┬────┬────┬────┬────┬──  supply m³/h                                        │
│      1400 1800 2200 2600 2780                                                      │
│ MINIMUM SUPPLY  1,950 m³/h with fans (−30 %) · 2,600 without · fan energy −58 %     │
│ FAN-FIRST  24 °C no fans vs 26.5 °C fans: cooling −31 %, SET −0.4 K                │
│  scenario         T occ   PMV±0.5  DR    CO₂    checks   run                       │
│  reduced-supply   24.8    94 %     6 %   720    ● ● ●    [Watch]                   │
│  no-fans          24.9    61 %     2 %   735    ○ ● ●    [Watch]                   │
└────────────────────────────────────────────────────────────────────────────────────┘
```

## W5. Facility hall: stratification (PR 13)

```text
┌────────────────────────────────────────────────────────────────────────────────────┐
│ Departure hall · Section x = 75 m · (Temp)              Heights 1.1 2.5 5 9 17 m   │
│ 18 m ┌──────────────────────────────────────────────────────────────────────────┐ │
│      │ ░░░░░░░░░░░░░░ 31–33 °C roof space (left warm by design) ░░░░░░░░░░░░░░░░│ │
│  9 m │ ▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒ 27–29 °C ▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒ │ │
│  5 m │ ⇢⇢⇢ nozzle jets          ⇠⇠⇠                                              │ │
│  2 m │ ▓▓▓▓▓▓▓▓ 24–25 °C occupied zone ▓▓▓▓▓▓  ▪▪▪▪ queue (crowd 1.2 m²/pax)       │ │
│      └──────────────────────────────────────────────────────────────────────────┘ │
│ Occupied-zone load 410 kW · Roof 32 °C · Stratification ✓ · Tiles: zoom for 0.5 m   │
└────────────────────────────────────────────────────────────────────────────────────┘
```

## W6. Whole terminal (PRs 14–15)

```text
┌───────────────────────────────────────────────────────────────────────────────────────────┐
│ Demo terminal   Level (L1)(L2●)   Colour (Temp●)(PMV)(Spare kW)(CO₂)   Outdoor 33 °C      │
│ ┌──────────────────────────────────────────────────────────────────────────────────────┐ │
│ │ ┌───────────────┐  ⇄ 4.1 m³/s  ┌───────────┐                                         │ │
│ │ │ Departure hall│◄────────────►│ Check-in  │  ○ 27.4 °C short 38 kW                  │ │
│ │ │ ● 24.6 °C     │              └───────────┘                                         │ │
│ │ └──────┬────────┘                                                                     │ │
│ │        │ ⇵ 1.2 m³/s                                                                   │ │
│ │ ┌──────┴────────────────────────────┐   ✈ A320 at gate 3 ── bridge ── Holdroom 3     │ │
│ │ │ Pier A  ◐ 25.8 °C   (CFD ✓ drill) │                       ◐ 25.9 °C                │ │
│ │ └───────────────────────────────────┘                                                  │ │
│ └──────────────────────────────────────────────────────────────────────────────────────┘ │
│ Level A: network solved in 0.2 s ·  Selected: Check-in  [Drill down with CFD] [Group…]    │
│ [Run whole terminal on cluster…]  → est. 96 M cells · 20 nodes · ~11 h · ≈ US$370 [Confirm]│
└───────────────────────────────────────────────────────────────────────────────────────────┘
```

Spaces with a finished drill-down show "CFD ✓"; their values feed back into the network
([08](08-terminal.md)).

## W7. Aircraft cabin and the gate (PRs 17–18)

```text
┌──────────────────────────────────────────────┬─────────────────────────────────────────────┐
│ A320 cabin, rows 10–17 · cruise (75 kPa)      │ AT THE GATE · PCA 2.1 kg/s at 2 °C           │
│ Section at row 13 (Speed)                     │ cabin °C                                     │
│        ╭───────────────────────────╮          │ 50 ┤╲                                         │
│      ╭─╯ ⇘ slot   crown   slot ⇙ ╰─╮          │ 40 ┤ ╲         snapshots ● run CFD at each  │
│     │ ↻  bins           bins  ↺    │          │ 30 ┤  ●──●╮                                  │
│     │ ▪▪▪   ▪▪▪  aisle  ▪▪▪   ▪▪▪  │          │ 26.7┤─ ─ ─ ●─ ─ limit (ASHRAE 161)           │
│     │ ▬▬▬   ▬▬▬         ▬▬▬   ▬▬▬  │          │ 23 ┤        ╰──●────                         │
│      ╲___⇣ floor returns ⇣_______╱            │    └──┬───┬───┬───┬── min                   │
│ PER SEAT  13A 13B 13C | 13D 13E 13F            │      0   10  20  30   ✓ 23–26.7 °C in 24 min │
│  T_op °C  22.1 22.4 22.6  22.5 22.3 22.0       │ PCA needed for 30 min: ≥ 1.8 kg/s at ≤ 4 °C  │
│  Age s    95   110  130   128  108  97         │ Door open to bridge ▯  bridge 29 °C          │
│ Checks ● T_op ● ΔT seat ◐ speed 13A 0.33 m/s   │ (sea-level PMV label shown in cruise)        │
└──────────────────────────────────────────────┴─────────────────────────────────────────────┘
```

## W8. Bus, train and car (PRs 19–20)

```text
┌───────────────────────────────────────────────────────────────────────────────────────────┐
│ MRT car · North–South line, 6 stops                    Time [▶] ──────●────── 03:40 / 09:00│
│ STOPS  ■ Orchard (UG, PSD 25 °C)  ■ Newton  □ Novena (elevated, 32 °C, sun) ■ Toa Payoh   │
│ DOORS  ▯▯▯▯ closed │▯▯▯▯ open 30 s│ closed │ ▯▯▯▯ open 40 s │                               │
│ ┌──────────────────────────────────────────────────────────────────────────────────────┐ │
│ │ Plan at 1.1 m (Temp)   ▪▪▪▪ standing 4/m²   ⇣ ceiling slots   ▯ doors (open: inflow) │ │
│ └──────────────────────────────────────────────────────────────────────────────────────┘ │
│ Car mean 25.3 °C · CO₂ 1,050 ppm · door inflow this stop 0.6 m³/s · target 25 °C ◐        │
├───────────────────────────────────────────────────────────────────────────────────────────┤
│ CAR · parked in sun 1 h, then driving 50 km/h · sun az 250° alt 55°                        │
│  Driver T_eq by segment (Nilsson zones)      head ● 24.1  torso ● 25.0  arms ◐ 28.3 (sun) │
│      ◯                                       legs ● 24.6  feet ● 23.9                      │
│     /█\   ← sun on right arm via side glass   Cabin air 62 °C → 26 °C in 11 min (pull-down)│
│     / \                                       PMV shown as indicative only                 │
└───────────────────────────────────────────────────────────────────────────────────────────┘
```

## W9. Report (PR 9)

```text
┌──────────────────────────────┐ ┌──────────────────────────────┐ ┌──────────────────────────────┐
│ Can supply be reduced?       │ │ METHOD                       │ │ RESULTS @ 1.1 m              │
│ Office, Level 6 · 2026-11-20 │ │ OpenFOAM v2512, RNG k-ε +    │ │ [Temp] [Speed] [PMV ASHRAE]  │
│                              │ │ buoyancy; graded grid 82 k;  │ │ ┌────┐ ┌────┐ ┌────┐         │
│ ANSWER                       │ │ GCI 3.1 %; energy 0.6 %;     │ │ │▓▓▒░│ │░▒▓▒│ │▒▒░░│         │
│ Yes: 1,950 m³/h with fans    │ │ validated V1–V7 (summary)    │ │ └────┘ └────┘ └────┘         │
│ keeps PMV ±0.5 on 92 % and   │ │ ASSUMPTIONS (from YAML)      │ │ CHECKS ● ● ◐                 │
│ DR < 20 %; fan energy −58 %  │ │ U wall 0.5 · glazing 40 % …  │ │ Uncertainty band ±0.4 K      │
└──────────────────────────────┘ └──────────────────────────────┘ └──────────────────────────────┘
```

## W10. Phone (all PRs)

```text
┌────────────────────────────┐
│ Office L6 ▾  fan-first ▾   │
├────────────────────────────┤
│ ⑤ Solve ● 41 %  ⑥ ○        │
│ (Temp)(Speed)(PMV)(more ▾) │
│ 0.1 [1.1] 1.7 m            │
│ ┌────────────────────────┐ │
│ │ top-view heatmap       │ │
│ │ ◇ ◎ ▪ ● ◐ markers      │ │
│ └────────────────────────┘ │
│ Air 25.9 · PMV −0.2 · 92 % │
│ ● zone ● fans ◐ diffuser 1 │
│ RUNS ● fan-first ✓ [Watch] │
├────────────────────────────┤
│ [Scenario] [Edit] [Run CFD]│ ← pinned; Edit opens the YAML pane full screen
└────────────────────────────┘
```

## W11. True 3D replay (PR 4b)

```text
┌───────────────────────────────────────────────────────────────────────────────────────────────┐
│ ① ✓  ② ✓  ③ ✓  ④ ✓  ⑤ ● Solve  ⑥ ○          View (3D●)(Top)(Section)   Camera [iso ▾]         │
├──────────────────────────────────────────────────────────────────┬────────────────────────────┤
│                     ╱‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾╲               │ LAYERS                     │
│                   ╱   ◇ ⇣⇣⇣ streamlines from diffuser ╲            │ ☑ Slices  0.1 ☑1.1 ☑1.7 ☐  │
│                 ╱    ↙   ↘        ◎ fan jet ⇣           ╲          │ ☑ Surface Temp = [26.0]°C  │
│                │  ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~     │         │    ───────●──── 22 … 30    │
│                │  ░░ 26 °C surface (warm air above) ░░  │         │ ☑ Flow    seeds: diffusers │
│                │  · · · particles drifting · · ·  ▪ ▪   │         │           fans, doors      │
│                │ ▤▤▤▤ slice 1.1 m ▤▤▤▤▤▤▤▤▤▤▤▤▤▤▤▤▤▤    │         │ ☑ Particles 2,000  ×1      │
│                │ ▤▤▤▤ slice 0.1 m ▤▤▤▤▤▤▤▤▤▤▤▤▤▤▤▤▤▤    │         │ ☐ Points  T > [25] °C      │
│                 ╲________________________________________╱          │ ☐ Clip    (x)(y)(z) ──●──  │
│                                                                  │ Colour  (Temp●)(Speed)(CO₂)│
├──────────────────────────────────────────────────────────────────┴────────────────────────────┤
│ [▶] ─────────────────●──────────────  it 2,400 / 3,100   ☑ Follow the run   [Export video]   │
│ 22 °C ■■■■■■■■■■■■■■■■■■■■ 30 °C       Snapshot 39 of 52 · 3D: all 18,240 air cells           │
└───────────────────────────────────────────────────────────────────────────────────────────────┘
```

For runs made before 3D replay, the Layers panel is greyed out ("recorded before 3D replay") and
the view shows the slice as today.

## How to use these

- Build each wireframe with the PR named in its heading; the numbers shown are illustrative.
- If a screen needs a layout decision not shown here, follow today's page and note it in
  [progress.md](progress.md) under **Plan changes**.
- An HTML mockup (like the first plan's `mockup.html`) can be made from these if the user wants
  to click through them before building.
