#!/usr/bin/env bash
# Deploy or upgrade TraceForge on a single server with Docker Compose.
#
#   deploy/deploy.sh <version> [--build] [--skip-backup]
#
# Steps: back up the database and media, pull (or build) the images, apply migrations, run the
# preflight checks, start the new version, and wait until it reports ready. If the new version
# does not become ready, the previous version is started again. Database migrations are not
# reversed automatically: restore the backup taken in step 1 if a migration must be undone.
set -euo pipefail

cd "$(dirname "$0")"
ENV_FILE=.env.production
STATE_FILE=.last-good-version
COMPOSE=(docker compose -f docker-compose.prod.yml --env-file "$ENV_FILE")

usage() { echo "usage: $0 <version> [--build] [--skip-backup]" >&2; exit 2; }

[[ $# -ge 1 ]] || usage
VERSION=$1; shift
BUILD=false
BACKUP=true
for arg in "$@"; do
  case $arg in
    --build) BUILD=true ;;
    --skip-backup) BACKUP=false ;;
    *) usage ;;
  esac
done
[[ $VERSION =~ ^[A-Za-z0-9._-]+$ ]] || { echo "invalid version: $VERSION" >&2; exit 2; }
[[ -f $ENV_FILE ]] || { echo "missing deploy/$ENV_FILE (copy .env.production.example)" >&2; exit 1; }

log() { printf '[deploy %s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }

PREVIOUS=""
[[ -f $STATE_FILE ]] && PREVIOUS=$(<"$STATE_FILE")
export TRACEFORGE_VERSION=$VERSION

if [[ $BACKUP == true && -n $PREVIOUS ]]; then
  log "backing up the database and media"
  ./backup.sh
fi

if [[ $BUILD == true ]]; then
  log "building images for $VERSION"
  "${COMPOSE[@]}" build api frontend
else
  log "pulling images for $VERSION"
  "${COMPOSE[@]}" pull api frontend
fi

log "starting the database and applying migrations"
"${COMPOSE[@]}" up -d db
"${COMPOSE[@]}" run --rm migrate

log "running preflight checks"
"${COMPOSE[@]}" run --rm --no-deps api python -m app.core.preflight

log "starting $VERSION"
"${COMPOSE[@]}" up -d --remove-orphans api worker frontend caddy

wait_ready() {
  for _ in $(seq 1 30); do
    if "${COMPOSE[@]}" exec -T api python -c \
      "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health/ready', timeout=4)" \
      >/dev/null 2>&1; then
      return 0
    fi
    sleep 4
  done
  return 1
}

if wait_ready; then
  echo "$VERSION" > "$STATE_FILE"
  log "$VERSION is ready"
else
  log "$VERSION did not become ready"
  "${COMPOSE[@]}" logs --tail 80 api worker >&2 || true
  if [[ -n $PREVIOUS && $PREVIOUS != "$VERSION" ]]; then
    log "rolling back to $PREVIOUS"
    export TRACEFORGE_VERSION=$PREVIOUS
    "${COMPOSE[@]}" up -d --remove-orphans api worker frontend caddy
  fi
  exit 1
fi
