# Notes on this repository

This page is for developers of the EngDevt DT repository. It says how the simulation demo relates
to the rest of the repository, which conventions it follows, and how it could become part of the
console later. To run the demo, see the [README](README.md).

## Where it sits

The demo lives in `resources/simulation/`, next to the other hand-run tools in `resources/`. It
is standalone:

- It doesn't import `packages/` or call any service, and nothing in the repository calls it.
- It has its own `pyproject.toml`, `uv.lock`, `ruff.toml`, `lint.sh`, Dockerfile and
  `docker-compose.yml`, like `resources/kinesis/` and `resources/pubsub/`.
- CI doesn't build, lint or test it. Run `./lint.sh` and `uv run pytest` by hand before a pull
  request.
- Its Terraform in `deploy/` is separate from `infra/`, with local state. It creates its own ECR
  repository, instance, security group and IAM role, and leaves the app's stacks alone.
- The root `docker-compose.yml` doesn't start it.

It is listed in `resources/README.md` and `docs/project-readmes.md`.

## Conventions it follows

- Python 3.14 with `uv`; FastAPI, Pydantic v2 and `httpx2` for tests, as in the services.
- `ruff` at 88 characters with the target rule sets (`E`, `F`, `W`, `I`, `UP`, `B`, `SIM`, `D`,
  `PT`, `RUF`) and Google docstrings: it starts in the target style rather than the old
  320-character style the other `resources/` tools use.
- One concern per module, named for what it does, with tests at mirrored paths under `tests/`.
- three.js on the page, the library the console already uses for 3D. The page loads it from a
  CDN at a pinned version, so the demo has no frontend build.

New dependencies, none of them used elsewhere in the repository:

| Dependency | Why |
| --- | --- |
| OpenFOAM v2512 (`opencfd/openfoam-run` image) | The CFD solver and meshing tools |
| `pythermalcomfort` | PMV, PPD and the ASHRAE 55 cooling effect |
| `numpy` | Cell selection and post-processing |

## How it could join the console

If the demo is adopted, a feature plan in `plans/` would cover these, roughly in order:

1. **Comfort maths into `packages/`.** `room.py`, `loads.py`, `energy_balance.py`,
   `mean_radiant.py`, `room_comfort.py` and `estimate_room.py` don't depend on FastAPI or
   OpenFOAM, so they can move into a new `engdevt_dt` subpackage with its own extra. The instant
   estimate becomes an analytics route.
2. **Rooms from the twin.** The console already has `rooms` (3D scans) and `room_assets` (asset
   positions in a room). A default scene could take the footprint from the scan and place FCUs
   from `room_assets` as supplies and returns.
3. **Runs on Fargate.** The services run on at most 1 vCPU and 2 GB, and Lambdas stop at 15
   minutes, so CFD runs need their own Fargate task (up to 16 vCPU), started by the backend.
   Run state would move from `runs/` folders to a Postgres table, and results to the private
   bucket.
4. **A tab on the room page**, using the existing room 3D view for the slices.
5. **Calibration.** No fleet reports room air temperature or humidity today; the model can't be
   checked against a real room until sensors are installed.
