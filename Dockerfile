# OpenFOAM v2512 with its environment set up by the /openfoam/run entrypoint.
FROM opencfd/openfoam-run:2512

COPY --from=ghcr.io/astral-sh/uv:0.11.6 /uv /usr/local/bin/uv

# The container runs as root, which Open MPI refuses unless told otherwise.
# Idle MPI ranks yield the CPU, so runs side by side (a validation set next to a
# page run) don't starve each other's set-up while ranks spin.
ENV OMPI_ALLOW_RUN_AS_ROOT=1 \
    OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1 \
    OMPI_MCA_mpi_yield_when_idle=1 \
    UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY simulation ./simulation
COPY rooms ./rooms
COPY validation ./validation
COPY sweeps ./sweeps
COPY library ./library
COPY main.py index.html terminal.html ./

# `simulate ROOM` runs the command-line simulation with OpenFOAM's environment,
# which `docker compose exec` doesn't set up on its own.
RUN printf '#!/bin/sh\nexec /openfoam/run /app/.venv/bin/python -m simulation.case "$@"\n' \
      > /usr/local/bin/simulate \
    && chmod +x /usr/local/bin/simulate

# The image's release tag, recorded in every run's summary (C48); set by
# deploy/cluster/run-terminal.sh, which pushes one immutable image per commit.
ARG SOLVER_IMAGE="local build"
ENV SOLVER_IMAGE=${SOLVER_IMAGE}

EXPOSE 8090
CMD ["/app/.venv/bin/uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8090"]
