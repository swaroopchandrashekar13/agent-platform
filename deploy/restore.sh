#!/usr/bin/env bash
# Restore a backup made by backup.sh. This REPLACES the current database and media files.
#
#   deploy/restore.sh backups/20260101T000000Z
set -euo pipefail

cd "$(dirname "$0")"
COMPOSE=(docker compose -f docker-compose.prod.yml --env-file .env.production)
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
