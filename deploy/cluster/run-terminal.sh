#!/bin/bash
# Run a whole terminal as one CFD case on a ParallelCluster made for it, then delete
# the cluster, even on failure (part 08, level C).
#
#   deploy/cluster/run-terminal.sh rooms/terminals/demo-terminal.yaml [SCENARIO]
#
# Needs: the AWS CLI with credentials, `pcluster` (AWS ParallelCluster 3), Docker with
# buildx for arm64, uv, and `terraform apply` done in this folder. It prints the
# nodes, hours and cost (with the on-demand price from the AWS price list) and asks
# before creating anything. Results land in runs/RUN_ID, as a local run would.
set -euo pipefail
terminal="${1:?terminal file}"
scenario="${2:-}"
mesh="${MESH:-facility}"
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
tf() { terraform -chdir="$here" output -raw "$1"; }
region=$(tf region)
bucket=$(tf runs_bucket)
repository=$(tf solver_repository)
scenario_args=()
[ -n "$scenario" ] && scenario_args=(--scenario "$scenario")

# 1. Size it and ask.
price=$(aws pricing get-products --region us-east-1 --service-code AmazonEC2 \
  --filters "Type=TERM_MATCH,Field=instanceType,Value=hpc7g.16xlarge" \
            "Type=TERM_MATCH,Field=regionCode,Value=$region" \
            "Type=TERM_MATCH,Field=operatingSystem,Value=Linux" \
            "Type=TERM_MATCH,Field=tenancy,Value=Shared" \
            "Type=TERM_MATCH,Field=preInstalledSw,Value=NA" \
            "Type=TERM_MATCH,Field=capacitystatus,Value=Used" \
  --query 'PriceList[0]' --output text | python3 -c '
import json, sys
text = sys.stdin.read().strip()
if not text or text == "None":
    sys.exit()
terms = json.loads(text)["terms"]["OnDemand"]
dims = next(iter(terms.values()))["priceDimensions"]
print(next(iter(dims.values()))["pricePerUnit"]["USD"])')
price_args=()
[ -n "$price" ] && price_args=(--price-per-node-hour "$price")
cd "$repo"
plan=$(uv run python -m simulation.terminal_case plan "$terminal" "${scenario_args[@]}" \
  --mesh "$mesh" "${price_args[@]}" --json)
nodes=$(echo "$plan" | python3 -c 'import json,sys; print(json.load(sys.stdin)["nodes"])')
fits=$(echo "$plan" | python3 -c 'import json,sys; print(json.load(sys.stdin)["fits"])')
grid=$(echo "$plan" | python3 -c 'import json,sys; print(json.load(sys.stdin)["grid_cells"])')
uv run python -m simulation.terminal_case plan "$terminal" "${scenario_args[@]}" \
  --mesh "$mesh" "${price_args[@]}"
[ -n "$price" ] || echo "No price found for hpc7g.16xlarge in $region: is it offered there?"
[ "$fits" = "True" ] || { echo "It won't fit in a node's memory; use a coarser mesh."; exit 1; }
read -r -p "Create the cluster and start? [y/N] " answer
[ "$answer" = "y" ] || exit 0

# 2. The release's solver image, tagged once and never overwritten.
version=$(git -C "$repo" describe --tags --always --dirty)
case "$version" in *-dirty) echo "Commit first: the image is tagged by commit."; exit 1 ;; esac
image="$repository:$version"
aws ecr get-login-password --region "$region" |
  docker login --username AWS --password-stdin "${repository%%/*}"
if ! aws ecr describe-images --region "$region" --repository-name "${repository#*/}" \
     --image-ids imageTag="$version" >/dev/null 2>&1; then
  docker buildx build --platform linux/arm64 \
    --build-arg SOLVER_IMAGE="$image" -t "$image" --push "$repo"
fi

# 3. The run folder, and the code at this commit, in the bucket.
run_id=$(uv run python -m simulation.terminal_case request "$terminal" \
  "${scenario_args[@]}" --mesh "$mesh" --runs "$repo/runs")
aws s3 sync "$repo/runs/$run_id" "s3://$bucket/runs/$run_id" --only-show-errors
git -C "$repo" archive --format=tar.gz "$version" -o "/tmp/app-$version.tar.gz"
aws s3 cp "/tmp/app-$version.tar.gz" "s3://$bucket/app/$version.tar.gz" --only-show-errors

# 4. The cluster, deleted when this script ends however it ends.
cluster="terminal-${run_id//_/-}"
config=$(mktemp)
REGION="$region" SUBNET_ID=$(tf subnet_id) NODE_POLICY_ARN=$(tf node_policy_arn) \
  NODE_SETUP_URI=$(tf node_setup_uri) NODES="$nodes" \
  SHARED_GB=$(( grid / 2000000 + 100 )) \
  envsubst < "$here/cluster.yaml.tpl" > "$config"
delete() {
  echo "Deleting cluster $cluster"
  pcluster delete-cluster --region "$region" --cluster-name "$cluster" >/dev/null || true
}
trap delete EXIT
pcluster create-cluster --region "$region" --cluster-name "$cluster" \
  --cluster-configuration "$config" >/dev/null
until [ "$(pcluster describe-cluster --region "$region" --cluster-name "$cluster" \
          --query clusterStatus | tr -d '"')" = "CREATE_COMPLETE" ]; do sleep 30; done
head=$(pcluster describe-cluster --region "$region" --cluster-name "$cluster" \
  --query headNode.instanceId | tr -d '"')

# 5. On the head node: fetch the code, run folder and image; submit; wait.
remote() {
  aws ssm send-command --region "$region" --instance-ids "$head" \
    --document-name AWS-RunShellScript --timeout-seconds 600 \
    --parameters "commands=[\"$1\"]" --query Command.CommandId --output text
}
wait_for() {
  while true; do
    status=$(aws ssm get-command-invocation --region "$region" --command-id "$1" \
      --instance-id "$head" --query Status --output text 2>/dev/null || echo Pending)
    case "$status" in
      Success) return 0 ;;
      Failed|Cancelled|TimedOut) echo "Head node command $status"; return 1 ;;
      *) sleep 30 ;;
    esac
  done
}
sif="/shared/solver-$version.sif"
setup="mkdir -p /shared/app /shared/runs && cd /shared/app && aws s3 cp s3://$bucket/app/$version.tar.gz - | tar xz && aws s3 sync s3://$bucket/runs/$run_id /shared/runs/$run_id && export APPTAINER_DOCKER_USERNAME=AWS APPTAINER_DOCKER_PASSWORD=\$(aws ecr get-login-password --region $region) && apptainer pull $sif docker://$image && uv sync --frozen --no-dev"
wait_for "$(remote "$setup")"
submit="cd /shared/app && sbatch --parsable --nodes=$nodes --export=ALL,RUN_ID=$run_id,BUCKET=$bucket,SOLVER_IMAGE=$image,SOLVER_SIF=$sif,CELL_BUDGET=$grid deploy/cluster/job.sh"
job_command=$(remote "$submit")
wait_for "$job_command"
job=$(aws ssm get-command-invocation --region "$region" --command-id "$job_command" \
  --instance-id "$head" --query StandardOutputContent --output text | tr -d '[:space:]')
echo "Slurm job $job for run $run_id on $nodes nodes"
while true; do
  state=$(aws ssm get-command-invocation --region "$region" --instance-id "$head" \
    --command-id "$(remote "sacct -j $job -X -n -o State | head -1")" \
    --query StandardOutputContent --output text 2>/dev/null | tr -d '[:space:]' || true)
  case "$state" in
    COMPLETED) break ;;
    FAILED|CANCELLED*|TIMEOUT|OUT_OF_MEMORY) echo "Job $state"; break ;;
    *) sleep 300 ;;
  esac
done

# 6. Results back where the page finds them.
aws s3 sync "s3://$bucket/runs/$run_id" "$repo/runs/$run_id" --only-show-errors
uv run python -m simulation.terminal_case compare "$terminal" "${scenario_args[@]}" \
  "$repo/runs/$run_id" || true
echo "Run $run_id is in runs/$run_id"
