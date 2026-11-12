# 6. Rollout

## PRs

CI doesn't build or test `resources/`, so each PR is checked by hand: `uv run pytest` and
`./lint.sh` in the folder, plus the image build.

1. **Model and solver** ([01](01-comfort-model.md), [02](02-solver.md)). Scene, energy balance,
   comfort, case builder and CLI. Also the Dockerfile and docker-compose, so the CLI runs in the
   image. Includes the four scenes and checks 1, 2 and 6 from [05](05-validation.md).
2. **Web app** ([03](03-web-app.md)). `main.py`, `runs.py` and `index.html`.
3. **Deploy and docs** ([04](04-deploy.md), [05](05-validation.md)). `deploy/`, the folder README
   with the validation results, and the `resources/README.md` and `docs/project-readmes.md` rows.

Splitting this way keeps each PR reviewable. PR 1 can be demoed from the command line alone.

## Environments

Everything runs only when asked.

| Step | Where | Check |
| --- | --- | --- |
| After PR 1 | Laptop: `docker compose run --rm simulation python -m simulation.case scenes/reference_room.json` | `runs/<id>/summary.json` passes [05](05-validation.md) check 3 at `coarse` |
| After PR 2 | Laptop: `docker compose up` | Page works on desktop and a phone on the same network, via a temporary `0.0.0.0` bind |
| After PR 3 | AWS Dev account: `terraform apply` in `deploy/`, push the image | Port forward opens; a `fine` reference run finishes; runtime recorded |

## Demo checklist

- [ ] Instance started 10 min before; port forward open
- [ ] `fine` reference run already done (about 30 to 60 min)
- [ ] Walk through: reference → instant estimate → reduced supply (coarse, run live) → fans off
- [ ] Show plain against adjusted PMV in the fan jets
- [ ] Instance stopped afterwards

## Watch

- `aws ec2 describe-instances` after each demo, to confirm the instance is stopped.
- Cost Explorer filtered on the `name_prefix` tag once a week while the demo exists.

## Undoing it

| Step | Roll back |
| --- | --- |
| AWS | `terraform destroy` in `deploy/` |
| Repo | Delete `resources/simulation/` and the two index rows; nothing else depends on it |
