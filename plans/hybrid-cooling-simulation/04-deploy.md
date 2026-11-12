# 4. Deploy

The demo runs the same image on a laptop or on one EC2 instance. Every step to set it up, run it,
deploy it and tear it down goes in `resources/simulation/README.md`, so the folder stands on its
own.

## Image

`Dockerfile`:

- `FROM opencfd/openfoam-run:<pinned version>` (v2406 or later). Check for an arm64 build for
  Apple silicon. Without one, local runs use `--platform linux/amd64` emulation and stay on the
  `coarse` mesh.
- Installs `uv`, then `uv sync --frozen --no-dev` into the image.
- Copies `simulation/`, `main.py`, `index.html` and `scenes/`.
- Runs `uvicorn main:app --host 0.0.0.0 --port 8090` with OpenFOAM's environment sourced.

`docker-compose.yml`:

- One service, `simulation`, published on `127.0.0.1:8090:8090`.
- `./runs` mounted at `/app/runs`, so results survive restarts.
- `shm_size: 1gb` for MPI.

`.env.example`:

- `SIMULATION_MAX_CORES`, which defaults to all cores.
- `AWS_REGION=ap-southeast-1` and `AWS_PROFILE`, used only by `deploy/`.

## EC2 (`deploy/`)

Terraform with local state (`deploy/terraform.tfstate`, gitignored). It is separate from `infra/`
and leaves the app's stacks alone (decision 11).

| File | Resources |
| --- | --- |
| `main.tf` | `aws_ecr_repository.simulation`. `aws_instance.simulation`: `c7i.4xlarge`, Amazon Linux 2023, 50 GB gp3, default VPC private or public subnet, no key pair, IMDSv2 required. `aws_security_group`: no ingress, egress 443 only |
| `iam.tf` | Instance role with `AmazonSSMManagedInstanceCore` and ECR pull on the one repo |
| `user_data.sh` | Installs Docker, logs in to ECR, pulls the image and runs it with `-p 127.0.0.1:8090:8090 -v /opt/simulation/runs:/app/runs --restart unless-stopped` |
| `variables.tf` | `region`, `instance_type` (default `c7i.4xlarge`), `name_prefix` (default `engdevt-simulation-demo`) |
| `outputs.tf` | `instance_id`, `ecr_repository_url` |

The SSM port forward replaces any public port, security group rule or login on the page:

```bash
aws ssm start-session --target "$INSTANCE_ID" \
  --document-name AWS-StartPortForwardingSession \
  --parameters '{"portNumber":["8090"],"localPortNumber":["8090"]}'
```

## The folder's README

`resources/simulation/README.md` follows the docs standard (`.claude/rules/docs.md`): one H1 with
an intro, sentence-case headings, numbered steps after "Before you begin", and placeholders in
`UPPER_SNAKE_CASE`. Sections:

1. **What it is.** Two paragraphs: what the demo shows, how the CFD works (short, linking to the
   method section), and that it is separate from the app.
2. **Before you begin.** Docker with at least 8 GB of memory, `uv`, and for AWS the AWS CLI, the
   Session Manager plugin and Terraform. Then `cp .env.example .env`.
3. **Run it locally.** `docker compose up --build`, then open `http://localhost:8090`.
4. **Run a case from the command line.** `docker compose run --rm simulation python -m
   simulation.case scenes/reference_room.json --mesh coarse`.
5. **Deploy to AWS.** Numbered steps:
   1. `cd deploy && terraform init && terraform apply`.
   2. Build and push:
      `docker build --platform linux/amd64 -t ECR_REPOSITORY_URL:latest .. && docker push ...`,
      after `aws ecr get-login-password | docker login ...`.
   3. Restart the container on the instance through
      `aws ssm send-command ... docker pull && docker restart`.
   4. Open the port forward, then `http://localhost:8090`.
6. **Stop and start between demos.** `aws ec2 stop-instances` and `start-instances`, and what each
   costs.
7. **Tear down.** `terraform destroy`, and that it deletes the ECR images and any runs on the
   instance.
8. **How the simulation works.** The method from README finding 1, the scene JSON fields, the mesh
   presets, the convergence rule, and how to read PMV and adjusted PMV.
9. **Limits.**
   - Steady state, no radiation, simplified fans.
   - Missing report inputs are assumed.
   - Not validated against sensors.
10. **Test and lint.** `uv run pytest`, then `./lint.sh`.

## Cost

These are estimates at Singapore on-demand list prices. Check them against the price list for the
account.

| Item | Rate | Note |
| --- | --- | --- |
| `c7i.4xlarge` running | about $0.85/h | Only while started |
| 50 GB gp3 | about $5/month | Charged while stopped |
| ECR | cents | A few image versions |

A one-hour demo plus one fine run is about $2. Stopping the instance between demos leaves the disk
cost only.

## Checks

- `terraform fmt -check -recursive resources/simulation/deploy`.
- `terraform plan` shows the ECR repo, instance, security group, role and profile, and nothing
  else.
- After apply, the port forward opens and `GET /scenes` returns the four scenes.

## Repo indexes

- `resources/README.md` gets a row: "Hybrid cooling simulation | Runs a room cooling CFD and
  comfort demo, locally or on one EC2 instance". Its setup line names `simulation` as a tool
  folder.
- `docs/project-readmes.md`, under **Debugging resources**, gets the same row. The section heading
  may need to become "Resources", since this one is a demo rather than a debugging tool.
  `update-docs` decides that.
