#!/bin/bash
# One whole-terminal solve as a Slurm job (submitted by run-terminal.sh on the head
# node). Requeued after a node failure, it resumes from the latest restart files,
# which the run writes about every two hours.
#SBATCH --job-name=terminal-cfd
#SBATCH --partition=solve
#SBATCH --ntasks-per-node=64
#SBATCH --exclusive
#SBATCH --requeue
#SBATCH --output=/shared/runs/%x-%j.log
set -euo pipefail
: "${RUN_ID:?}" "${BUCKET:?}" "${SOLVER_IMAGE:?}" "${SOLVER_SIF:?}" "${CELL_BUDGET:?}"
run_dir="/shared/runs/$RUN_ID"
cd /shared/app

export SIMULATION_TOOL_PREFIX="apptainer exec --bind /shared:/shared $SOLVER_SIF /openfoam/run"
export SIMULATION_MPI_LAUNCHER="srun --mpi=pmix"
export SIMULATION_RESTART_SECONDS=7200
export SIMULATION_CELL_BUDGET="$CELL_BUDGET"
export SIMULATION_NODES="$SLURM_JOB_NUM_NODES"
export SOLVER_IMAGE

# Results go to the bucket however the job ends; restart files stay on /shared.
upload() {
  aws s3 sync "$run_dir" "s3://$BUCKET/runs/$RUN_ID" \
    --exclude "case/processor*" --exclude "case/[0-9]*" --only-show-errors
}
trap upload EXIT

uv run --frozen python -m simulation.case.run_simulation "$run_dir" \
  --cores "$SLURM_NTASKS" --resume
