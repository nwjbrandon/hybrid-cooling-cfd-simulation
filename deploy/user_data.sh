#!/bin/bash
# Prepare the instance; the app starts once an image is pushed and start.sh runs.
set -euo pipefail

dnf install -y docker
systemctl enable --now docker
mkdir -p /opt/simulation/runs

cat > /opt/simulation/start.sh <<'SCRIPT'
#!/bin/bash
# Pull the latest image and (re)start the app on 127.0.0.1:8090.
set -euo pipefail
aws ecr get-login-password --region ${region} \
  | docker login --username AWS --password-stdin ${registry}
docker pull ${repository}:latest
docker rm -f simulation 2>/dev/null || true
docker run -d --name simulation --restart unless-stopped \
  -p 127.0.0.1:8090:8090 \
  -v /opt/simulation/runs:/app/runs \
  --shm-size 1g \
  -e SIMULATION_MAX_CORES="$(nproc)" \
  ${repository}:latest
SCRIPT
chmod +x /opt/simulation/start.sh

# Start now if an image was pushed before this instance was created.
/opt/simulation/start.sh || echo "No image yet: push one, then run /opt/simulation/start.sh"
