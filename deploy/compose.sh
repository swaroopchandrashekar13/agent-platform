# shellcheck shell=bash
# Sourced by deploy.sh, backup.sh and restore.sh (run from the deploy/ directory).
# Sets COMPOSE to the docker compose command for this server: the production stack, plus the
# small-server settings when deploy/.env.production has TRACEFORGE_SERVER_SIZE=small.

ENV_FILE=${ENV_FILE:-.env.production}
COMPOSE=(docker compose -f docker-compose.prod.yml)
if [[ -f $ENV_FILE ]]; then
  _size=$(sed -n 's/^TRACEFORGE_SERVER_SIZE=//p' "$ENV_FILE" | tail -n 1 | tr -d "\"'[:space:]")
  if [[ $_size == small ]]; then
    COMPOSE+=(-f docker-compose.small.yml)
  elif [[ -n $_size && $_size != default ]]; then
    echo "TRACEFORGE_SERVER_SIZE must be small or default, not: $_size" >&2
    exit 2
  fi
  unset _size
fi
COMPOSE+=(--env-file "$ENV_FILE")
