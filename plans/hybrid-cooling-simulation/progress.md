# Progress

Built on `.claude/worktrees/hybrid-cooling-simulation`, branch `worktree-hybrid-cooling-simulation`.
Not committed yet.

## Verified (2026-11-12)

- [x] Reference inputs from the Megagenix PDF: 2,780 m³/h at 15°C, 4 bladeless fans, 24 people, 829 W of lights, 33°C outdoors
- [x] `opencfd/openfoam-run:2512` has arm64 and amd64 images; `buoyantBoussinesqSimpleFoam` is in it
- [x] `pythermalcomfort` 4.8.1 works on Python 3.14 with numpy arrays; matches ISO 7730 Annex D
- [x] `blockMesh` numbers cells x fastest, then y, then z; `subsetMesh` keeps their order (checked against `writeCellCentres`)
- [x] Fan momentum source diverges on coarse cells; `meanVelocityForce` crashes with 8 ranks; fixed velocity works
- [x] Relaxation p_rgh 0.3, U 0.3, T 0.5 keeps the office stable with 3.5 kW of glazing gain
- [x] Every room's energy balance closes within 1.5% on coarse (see `how-it-works.md`)
- [x] Terraform `fmt` and `validate` pass

## To verify

- [ ] Fine-mesh runtimes on `c7g.4xlarge`
- [ ] Which AWS account and region hosts the demo
- [ ] Who sees the demo, and when

## Decisions (README)

- [ ] 1. Standalone in `resources/simulation/`
- [ ] 2. OpenFOAM v2512
- [ ] 3. One image, one run at a time
- [ ] 4. Runs as folders under `runs/`
- [ ] 5. Room library + upload/download
- [ ] 6. Uniform grid cut by `subsetMesh`
- [ ] 7. RNG k-ε, Boussinesq, volume heat sources
- [ ] 8. `pythermalcomfort`
- [ ] 9. Fans as fixed velocity
- [ ] 10. Radial ceiling diffusers
- [ ] 11. three.js + canvas heatmaps
- [ ] 12. Settle on outlet temperature and heat balance
- [ ] 13. `c7g.4xlarge` with SSM port forward
- [ ] 14. Probe snapshots and pipeline stepper

## Built

- [x] Scaffold: `pyproject.toml`, `uv.lock`, `ruff.toml` (88, target rules), `lint.sh`, `.gitignore`, `.dockerignore`, `.env.example`
- [x] `room.py`, `loads.py`, `energy_balance.py`, `mean_radiant.py`, `room_comfort.py`, `estimate_room.py`, `rooms.py`, `runs.py`, `run_queue.py`
- [x] `case/`: `foam_format.py`, `mesh_grid.py`, `select_cells.py`, `write_case.py`, `read_fields.py`, `steady_state.py`, `summarise_results.py`, `run_simulation.py`, CLI
- [x] `main.py` routes; `index.html` (room library, upload/download, form, estimate, 3D/top/section, runs, links to runs)
- [x] Rooms: office (reference), gate holdroom, L-shaped lounge, meeting room, control room
- [x] Dockerfile (`simulate` command), docker-compose
- [x] `deploy/`: ECR, instance, security group, IAM, user data
- [x] Tests: unit tests pass; OpenFOAM smoke test passes in the container
- [x] `README.md`, `how-it-works.md`, `repo-notes.md`; rows in `resources/README.md` and `docs/project-readmes.md`; docs checker clean
- [x] Screenshots checked on desktop and phone width

## Watching in steps (07)

- [x] `slice_layers.py`, `mesh_preview.py`, `snapshots.py`; probes in `write_case.py`; stages in `run_simulation.py`
- [x] Routes: mesh, history, snapshots
- [x] Page: Watch, stepper, slider and play, follow, settling chart (checked live on the meeting room)
- [x] Tests (85 pass); smoke test sees snapshots; lint
- [x] README and how-it-works
- [x] Fixed: a CLI run was also started by the page's queue on restart (CLI runs are created `running`; the queue skips runs no longer queued)

## Rollout

- [ ] When asked: commit and open a PR
- [ ] When asked: `terraform apply` in `deploy/`, push the image, port forward, fine reference run
- [ ] Demo checklist (06)
- [ ] Stop the instance after each demo; `terraform destroy` when done
