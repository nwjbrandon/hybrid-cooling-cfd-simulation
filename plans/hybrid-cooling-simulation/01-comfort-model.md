# 1. Comfort model

The scene model and the fast maths sit in `resources/simulation/simulation/`. They have no FastAPI
or OpenFOAM imports, so they can move into `packages/` later.

## Folder layout (whole demo)

```text
resources/simulation/
├── README.md               setup, run, deploy, tear down (04)
├── .env.example  .gitignore  pyproject.toml  uv.lock  ruff.toml  lint.sh
├── Dockerfile  docker-compose.yml
├── main.py                 FastAPI app (03)
├── index.html              the web page (03)
├── scenes/                 reference_room.json and what-ifs (05)
├── simulation/
│   ├── scene.py            RoomScene and its parts (Pydantic)
│   ├── energy_balance.py   zone energy balance
│   ├── room_comfort.py     comfort at a point and over arrays
│   ├── estimate_room.py    the instant estimate
│   ├── constants.py
│   ├── runs.py             run folders on disk (03)
│   └── case/               OpenFOAM (02)
├── tests/                  mirrors simulation/
├── deploy/                 Terraform for one EC2 instance (04)
└── runs/                   gitignored
```

## `scene.py`

```python
class RoomScene(BaseModel):
    name: str
    footprint_m: list[tuple[float, float]]   # polygon, metres, x-y plane, z up
    height_m: float
    supplies: list[Supply]          # centre, size_m, flow_m3_h, temperature_c, direction
    returns: list[Opening]          # centre, size_m
    fans: list[Fan]                 # centre, diameter_m, flow_m3_h, direction, power_w, on
    obstacles: list[Box]            # tables, cabinets: min and max corners
    people: list[Person]            # position, posture: seated | standing, met
    heat_sources: list[HeatSource]  # lights and equipment: centre, size_m, watts
    walls: list[Wall]               # footprint edge, external, u_value, window_area_m2, window_u
    outdoor_c: float = 33.0
    rh_pct: float = 60.0
    clo: float = 0.5
    mesh: Literal["coarse", "fine"] = "coarse"
```

Validation:

- The polygon is closed and doesn't cross itself.
- Every object sits inside the room.
- There is at least one supply and one return.
- The total supply flow is above zero.

## `energy_balance.py`

`zone_energy_balance(scene) -> ZoneEstimate` treats the room as well mixed. It reports the room
temperature, the gains split by source in W, the supply capacity to 26°C in W, and the spare
capacity in W.

```python
supply_w_per_k = flow_m3_s * AIR_DENSITY_KG_M3 * AIR_CP_J_KG_K
gains_w = people * SENSIBLE_PER_PERSON_W + lights_w + equipment_w + fans_w + envelope_w(room_c)
room_c = supply_c + gains_w / supply_w_per_k   # fixed-point: envelope depends on room_c
```

`envelope_w` sums `u_value * area * (outdoor_c - room_c)` over the external walls and windows. The
constants in `constants.py` are 1.2 kg/m³, 1,006 J/kg·K and 75 W sensible per person.

## `room_comfort.py`

`room_comfort(air_c, radiant_c, speed_m_s, rh_pct, met, clo) -> ComfortResult` wraps
`pythermalcomfort` (decision 8):

- At or below 0.1 m/s: plain `pmv_ppd` (ISO 7730).
- Above 0.1 m/s: the ASHRAE 55 cooling effect, then PMV at the adjusted temperatures and 0.1 m/s.
  The result also carries the plain PMV, so the demo can show the difference from the report
  (README finding 3).

It takes numpy arrays, so the solver scores every slice cell in one call.

## `estimate_room.py`

`estimate_room(scene) -> RoomEstimate` runs the energy balance, then `room_comfort` at the mean
room temperature twice: at 0.1 m/s, and at a typical fan-zone speed of 0.8 m/s when any fan is on.
It returns both PMV values, the room temperature, the spare capacity and a one-line verdict:
"Comfortable", "Cool, supply could be reduced", "Too warm" or "Over capacity".

## Effect

| Scene | Estimate |
| --- | --- |
| Reference room (05) | about 18 to 19°C; PMV near −1 at still air; large spare capacity |
| Supply cut to 1,800 m³/h | warmer, PMV nearer 0 |
| Fans off | same temperature, PMV higher than with fans (no cooling effect) |

## Tests

`resources/simulation/tests/`:

- `test_scene.py`: the reference scene loads; a self-crossing polygon, a device outside the room
  and a missing return are each rejected.
- `test_energy_balance.py`:
  - `test_reference_no_envelope_about_18c`: 15 + 2.8 / 0.95 ≈ 18°C.
  - The envelope gain raises the temperature.
  - Zero flow raises an error.
- `test_room_comfort.py`:
  - Matches `pythermalcomfort` directly at 0.1 m/s.
  - `test_speed_lowers_pmv_when_warm`.
  - Accepts arrays.
- `test_estimate_room.py`: each verdict, and fans lowering PMV.

Run them with `uv run pytest` in the folder. They need no stores and aren't run by CI.
