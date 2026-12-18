#!/usr/bin/env bash
# One-time preparation of a fresh Ubuntu 24.04 server (for example an AWS t3.micro) for
# TraceForge. Run it on the server, from the repository folder:
#
#   sudo deploy/aws/setup-server.sh
#
# It adds 2 GB of swap, installs Docker Engine with the Compose plugin from Docker's own
# package repository, keeps Docker's logs small, and turns on automatic security updates.
# Running it again is safe: steps that are already done are skipped.
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "run with sudo: sudo $0" >&2; exit 1; }
# shellcheck source=/dev/null
. /etc/os-release
[[ ${ID:-} == ubuntu ]] || { echo "this script is for Ubuntu (found: ${ID:-unknown})" >&2; exit 1; }

SWAP_SIZE=${SWAP_SIZE:-2G}
log() { printf '[setup] %s\n' "$*"; }

# 1. Swap: a 1 GB server needs it for image builds and as a safety margin.
if ! swapon --show=NAME --noheadings | grep -q '^/swapfile$'; then
  log "adding $SWAP_SIZE of swap at /swapfile"
  fallocate -l "$SWAP_SIZE" /swapfile
  chmod 600 /swapfile
  mkswap /swapfile >/dev/null
  swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
else
  log "swap already on"
fi
# Use swap only when memory is really short.
echo 'vm.swappiness=10' > /etc/sysctl.d/90-traceforge.conf
sysctl -q --system

# 2. Docker Engine and the Compose plugin, from Docker's apt repository.
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
  log "installing Docker Engine and the Compose plugin"
  apt-get update -q
  apt-get install -y -q ca-certificates curl git
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
else
  log "Docker already installed"
fi

# Keep container logs from filling the disk.
if [[ ! -f /etc/docker/daemon.json ]]; then
  log "limiting Docker log size"
  printf '{\n  "log-driver": "json-file",\n  "log-opts": { "max-size": "20m", "max-file": "3" }\n}\n' \
    > /etc/docker/daemon.json
  systemctl restart docker
fi
systemctl enable --now docker >/dev/null

# Let the login user run docker without sudo (takes effect at the next login).
TARGET_USER=${SUDO_USER:-ubuntu}
if id "$TARGET_USER" >/dev/null 2>&1 && ! id -nG "$TARGET_USER" | grep -qw docker; then
  log "adding $TARGET_USER to the docker group (log out and back in for it to apply)"
  usermod -aG docker "$TARGET_USER"
fi

# 3. Automatic security updates (on by default on Ubuntu; make sure).
apt-get install -y -q unattended-upgrades >/dev/null
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' \
  > /etc/apt/apt.conf.d/20auto-upgrades

log "done. Memory and swap now:"
free -h
