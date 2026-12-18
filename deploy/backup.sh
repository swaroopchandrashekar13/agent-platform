#!/usr/bin/env bash
# Back up the TraceForge database and media files into deploy/backups/<timestamp>/.
# Keeps the 14 most recent backups. Copy them off the server too (see docs/OPERATIONS.md).
set -euo pipefail

cd "$(dirname "$0")"
# shellcheck source=/dev/null
source ./compose.sh
# Use the images of the version that is running now, so nothing is built or pulled here
# (deploy.sh calls backup.sh after it has chosen the new version).
if [[ -f .last-good-version ]]; then
  TRACEFORGE_VERSION=$(<.last-good-version)
  export TRACEFORGE_VERSION
fi
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
DEST=backups/$STAMP
KEEP=${KEEP_BACKUPS:-14}

umask 077
mkdir -p "$DEST"
"${COMPOSE[@]}" exec -T db pg_dump -U traceforge --format=custom traceforge > "$DEST/traceforge.dump"
"${COMPOSE[@]}" run --rm --no-deps -T --entrypoint tar api -C /data -czf - media > "$DEST/media.tar.gz"
( cd "$DEST" && sha256sum traceforge.dump media.tar.gz > SHA256SUMS )
echo "backup written to deploy/$DEST"

mapfile -t old < <(find backups -mindepth 1 -maxdepth 1 -type d | sort | head -n -"$KEEP")
for dir in "${old[@]}"; do
  rm -rf -- "${dir:?}"
done
