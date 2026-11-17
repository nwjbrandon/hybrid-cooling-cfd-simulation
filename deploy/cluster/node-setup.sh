#!/bin/bash
# Runs on every cluster node as ParallelCluster configures it (OnNodeConfigured):
# Apptainer, to run the release's solver image, and uv, for the Python side.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
add-apt-repository -y ppa:apptainer/ppa
apt-get update
apt-get install -y apptainer awscli
curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
