#!/usr/bin/env bash
# Write deploy/.env.production for a small single server, with fresh random secrets.
# Run it on the server, so the secrets are created there and never leave it:
#
#   deploy/aws/make-env.sh portal.swaroopchand.in
#
# It refuses to overwrite an existing deploy/.env.production. Review the file afterwards;
# every setting is explained in deploy/.env.production.example and docs/ENVIRONMENT.md.
set -euo pipefail

DOMAIN=${1:?usage: $0 <domain, for example portal.example.com>}
[[ $DOMAIN =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]] \
  || { echo "not a valid host name: $DOMAIN" >&2; exit 2; }

cd "$(dirname "$0")/.."
OUT=.env.production
[[ -e $OUT ]] && { echo "deploy/$OUT already exists; not overwriting it" >&2; exit 1; }
command -v openssl >/dev/null || { echo "openssl is needed" >&2; exit 1; }

db_password=$(openssl rand -hex 24)                       # letters and digits only
jwt_secret=$(openssl rand -hex 32)
vault_key=$(openssl rand -base64 32 | tr '+/' '-_')       # a Fernet key: 32 bytes, url-safe base64

umask 077
cat > "$OUT" <<ENV
# Written by deploy/aws/make-env.sh on $(date -u +%Y-%m-%d). Never commit this file.
# Keep a copy of TRACEFORGE_SECRETS_KEY somewhere safe: without it, secrets saved in the
# app (API keys, YouTube tokens) cannot be read again, even from a backup.

TRACEFORGE_DOMAIN=$DOMAIN
TRACEFORGE_FRONTEND_BASE_URL=https://$DOMAIN
TRACEFORGE_CORS_ORIGINS=["https://$DOMAIN"]

POSTGRES_PASSWORD=$db_password
TRACEFORGE_JWT_SECRET=$jwt_secret
TRACEFORGE_SECRETS_KEY=$vault_key

# Small server (1 to 2 GB of memory): one app process with the worker inside it.
TRACEFORGE_SERVER_SIZE=small
TRACEFORGE_WORKER_REPLICAS=0

# Images are built on this server: deploy/deploy.sh <version> --build
TRACEFORGE_REGISTRY=traceforge
TRACEFORGE_VERSION=latest

# Turn registration off (false) once your own account exists, then run deploy.sh again.
TRACEFORGE_ALLOW_REGISTRATION=true

# Models. Paid calls stay off unless you turn this on AND each user turns on their own budget.
TRACEFORGE_PAID_CALLS_ENABLED=false
TRACEFORGE_DEMO_PROVIDER_ENABLED=true

# Outbound actions stay off until you decide otherwise.
TRACEFORGE_EMAIL_SEND_ENABLED=false
TRACEFORGE_YOUTUBE_PUBLISH_ENABLED=false

TRACEFORGE_OTEL_ENABLED=false
TRACEFORGE_LOG_LEVEL=INFO
ENV
echo "wrote deploy/$OUT for https://$DOMAIN (permissions 600)"
