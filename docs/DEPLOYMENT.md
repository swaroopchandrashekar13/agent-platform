# Deploying TraceForge

This is the production setup prepared in Phase 6. It has been checked as far as possible without
a server: the files validate, the tests pass, and the app has been run locally in production-like
conditions. **Nothing has been deployed**, no cloud resources exist, and no images have been
published. Every step below is yours to run.

## What you get

```
             internet
                │  80/443
          ┌─────▼─────┐   free TLS certificates (Let's Encrypt)
          │   Caddy   │
          └──┬─────┬──┘
     /api/*  │     │  everything else
       ┌─────▼──┐ ┌▼──────────┐
       │  api   │ │ frontend  │  nginx, unprivileged, strict CSP
       └───┬────┘ └───────────┘
           │        ┌──────────┐
           ├────────┤ worker×N │  workflow workers (python -m app.worker)
           │        └────┬─────┘
       ┌───▼─────────────▼──┐
       │ PostgreSQL 16      │  not published on any port
       └────────────────────┘
  optional: otel-collector → Jaeger (traces) + Prometheus (metrics, alerts)
```

- Files: `deploy/docker-compose.prod.yml`, `deploy/Caddyfile`, `deploy/.env.production.example`,
  `deploy/deploy.sh`, `deploy/backup.sh`, `deploy/restore.sh`, `deploy/observability/`.
- Images: `backend/Dockerfile` (multi-stage, dependencies installed from `requirements.lock`
  with hashes, ffmpeg and fonts for the video pipeline, non-root user, health check) and
  `frontend/Dockerfile` target `prod` (static build served by nginx-unprivileged).
- Containers run read-only, drop all Linux capabilities and cannot gain privileges.

## Server requirements

> On a small free-tier server (1 GB of memory), follow [DEPLOY_AWS.md](DEPLOY_AWS.md) instead:
> it uses `TRACEFORGE_SERVER_SIZE=small` and adds swap, and was written for an AWS t3.micro.

- A Linux server with Docker Engine and the Compose plugin. 2 vCPUs and 4 GB RAM is enough to
  start; the video pipeline is the heaviest part (ffmpeg rendering).
- A domain name with an A/AAAA record pointing at the server, and ports 80 and 443 open.
- Disk for the database and media (`TRACEFORGE_MEDIA_MAX_USER_BYTES` caps each user, 2 GB by
  default).

Running a server costs money with most hosts. That choice and the account are yours.

## First deployment

```bash
git clone https://github.com/<you>/agent-platform.git && cd agent-platform
cp deploy/.env.production.example deploy/.env.production
chmod 600 deploy/.env.production
# Fill in TRACEFORGE_DOMAIN, POSTGRES_PASSWORD, TRACEFORGE_JWT_SECRET, TRACEFORGE_SECRETS_KEY,
# TRACEFORGE_FRONTEND_BASE_URL and TRACEFORGE_CORS_ORIGINS.
deploy/deploy.sh v0.6.0 --build      # builds the images on the server
```

`deploy.sh` then:

1. backs up the database and media (skipped on the very first deploy);
2. builds or pulls the images for that version;
3. starts PostgreSQL and applies migrations (`alembic upgrade head`) once;
4. runs `python -m app.core.preflight`, which refuses to continue if a production setting is
   unsafe, the database is unreachable or migrations did not apply;
5. starts the API, workers, dashboard and Caddy;
6. waits for `/api/health/ready`; if the new version is not ready in two minutes it starts the
   previous version again and exits with an error.

Create your account at `https://<your domain>/`, then set `TRACEFORGE_ALLOW_REGISTRATION=false`
and run `deploy/deploy.sh <same version>` so nobody else can sign up.

## The production settings guard

With `TRACEFORGE_ENVIRONMENT=production` the API and workers refuse to start when:

- `TRACEFORGE_JWT_SECRET` is missing or shorter than 32 characters;
- `TRACEFORGE_SECRETS_KEY` is missing;
- the database URL still uses the development password;
- `TRACEFORGE_CORS_ORIGINS` contains `*` or a non-https origin;
- `TRACEFORGE_COOKIE_SECURE` is false;
- `TRACEFORGE_FRONTEND_BASE_URL` (or the YouTube redirect, when configured) is not https.

They log a warning, but still start, when the demo model is on, registration is open, API docs
are exposed or the log level is DEBUG. API docs (`/docs`) are off in production unless
`TRACEFORGE_EXPOSE_API_DOCS=true`. Error messages name the setting, never its value.

## Upgrades and rollback

```bash
git fetch --tags && git checkout v0.6.1
deploy/deploy.sh v0.6.1 --build
```

The previous good version is kept in `deploy/.last-good-version`. Automatic rollback restarts the
old containers but does **not** reverse migrations. If a migration has to be undone, restore the
backup that `deploy.sh` took before upgrading (see OPERATIONS.md).

## Publishing images from GitHub (optional)

`.github/workflows/release.yml` builds both images and pushes them to the GitHub Container
Registry (free for public images) when you push a tag such as `v0.6.0`, or when you start it by
hand. It adds build provenance and an SBOM. Then set `TRACEFORGE_REGISTRY=ghcr.io/<you>` in
`deploy/.env.production` and run `deploy/deploy.sh v0.6.0` without `--build`.

The same workflow has a `deploy` job that is **off** until you set the repository variable
`DEPLOY_ENABLED=true`. It runs in the `production` environment; in the repository settings, give
that environment required reviewers so each deploy waits for a person's approval. It needs the
secrets `DEPLOY_SSH_KEY` and `DEPLOY_KNOWN_HOSTS` and the variables `DEPLOY_HOST`, `DEPLOY_USER`
and `DEPLOY_PATH`, and runs `deploy/deploy.sh <tag>` on the server over SSH.

## Dependencies

- Python: `backend/requirements.lock` pins every package with hashes. After changing
  `pyproject.toml`, regenerate it:
  `uv pip compile pyproject.toml --extra otel --python-version 3.13 --universal --generate-hashes --no-header -o requirements.lock`
- JavaScript: `frontend/package-lock.json`.
- Dependabot (`.github/dependabot.yml`) opens weekly update PRs; the Security workflow audits
  both lock files, scans for committed secrets and scans the backend image for known
  vulnerabilities.

## Scaling

- Workers: `TRACEFORGE_WORKER_REPLICAS`. Runs are claimed with `SELECT … FOR UPDATE SKIP LOCKED`,
  so any number of workers can share the queue safely.
- API: one process per container. Running several API containers needs a shared rate limiter,
  because the built-in limiter keeps its counts in memory (see SECURITY.md).
- Database connections: each process opens up to `TRACEFORGE_DB_POOL_SIZE +
  TRACEFORGE_DB_MAX_OVERFLOW` (20) connections. Keep the total under PostgreSQL's
  `max_connections` (200 in the bundled setup).
- Media files live on a Docker volume on one server. Several servers would need shared storage
  (for example S3-compatible object storage), which is not built.

## What was not done

- No server, cloud account, DNS record or registry was created, and nothing was deployed.
- Docker could not run in the build environment, so the images were not built here. The CI
  `containers` job builds them on every pull request and checks that the backend image imports
  and has ffmpeg's flite voice.
- No Kubernetes or Terraform: a single Compose host is the simplest setup that meets the spec.
  The containers, health checks and migrate step map directly onto Kubernetes if you need it.
