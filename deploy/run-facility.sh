#!/bin/bash
# Run one room on the facility instance and stop the instance afterwards, even on failure.
#
#   deploy/run-facility.sh ROOM [MESH]      e.g. deploy/run-facility.sh departure-hall
#
# Needs the AWS CLI with credentials, and `terraform apply` done with
# facility_instance_type set. The instance costs its hourly price while it runs; this
# script stops it when the run ends. Results stay on its disk in /opt/simulation/runs.
set -euo pipefail
room="${1:?room id}"
mesh="${2:-facility}"
cd "$(dirname "$0")"
instance=$(terraform output -raw facility_instance_id)
region=$(terraform output -raw region)
[ -n "$instance" ] || { echo "No facility instance: set facility_instance_type and apply"; exit 1; }

stop() {
  echo "Stopping $instance"
  aws ec2 stop-instances --region "$region" --instance-ids "$instance" >/dev/null
}
trap stop EXIT

aws ec2 start-instances --region "$region" --instance-ids "$instance" >/dev/null
aws ec2 wait instance-status-ok --region "$region" --instance-ids "$instance"
command_id=$(aws ssm send-command --region "$region" --instance-ids "$instance" \
  --document-name AWS-RunShellScript \
  --timeout-seconds 3600 \
  --parameters "executionTimeout=[\"43200\"],commands=[\"/opt/simulation/start.sh && docker exec simulation simulate $room --mesh $mesh --cores \$(nproc)\"]" \
  --query Command.CommandId --output text)
echo "Running $room on $mesh ($command_id); this can take hours"
while true; do
  status=$(aws ssm get-command-invocation --region "$region" --command-id "$command_id" \
    --instance-id "$instance" --query Status --output text 2>/dev/null || echo Pending)
  case "$status" in
    Success) echo "Done"; break ;;
    Failed|Cancelled|TimedOut) echo "Run $status"; exit 1 ;;
    *) sleep 60 ;;
  esac
done
