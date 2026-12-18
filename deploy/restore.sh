#!/usr/bin/env bash
# Restore a backup made by backup.sh. This REPLACES the current database and media files.
#
#   deploy/restore.sh backups/20260101T000000Z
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
SRC=${1:?usage: restore.sh backups/<timestamp>}
[[ -f $SRC/traceforge.dump && -f $SRC/media.tar.gz ]] || { echo "not a backup: $SRC" >&2; exit 1; }
( cd "$SRC" && sha256sum --check --quiet SHA256SUMS )

read -r -p "This replaces the live database and media with $SRC. Type 'restore' to go on: " answer
[[ $answer == restore ]] || { echo "cancelled"; exit 1; }

"${COMPOSE[@]}" stop api worker
"${COMPOSE[@]}" exec -T db pg_restore -U traceforge -d traceforge --clean --if-exists --no-owner < "$SRC/traceforge.dump"
"${COMPOSE[@]}" run --rm --no-deps -T --entrypoint sh api -c 'rm -rf /data/media && tar -C /data -xzf -' < "$SRC/media.tar.gz"
"${COMPOSE[@]}" start api worker
echo "restored from $SRC"
