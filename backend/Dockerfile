# syntax=docker/dockerfile:1
# Production image for the TraceForge API and workers.
#   docker build -t traceforge-backend ./backend
# Dependencies come from requirements.lock, pinned with hashes, so every build installs the
# same packages. Regenerate it after changing pyproject.toml (see docs/DEPLOYMENT.md).

FROM python:3.13-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
COPY requirements.lock ./
RUN pip install --require-hashes --no-deps -r requirements.lock
COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-deps . \
    && pip uninstall -y pip

FROM python:3.13-slim AS runtime
# ffmpeg (with its built-in flite voice) and DejaVu fonts are needed by the video pipeline.
# Debian security fixes released after the base image was built are applied too.
# pip is removed: nothing installs packages at run time, and its bundled copies of
# urllib3, msgpack and setuptools would otherwise ship in the image.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall -y pip \
    && useradd --system --uid 10001 --create-home --home-dir /home/app app \
    && mkdir -p /data/media && chown -R app:app /data
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TRACEFORGE_MEDIA_ROOT=/data/media
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
USER app
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health/live', timeout=4)"]
# Migrations are a separate step (`alembic upgrade head`), run once per release before the
# new version takes traffic; see deploy/deploy.sh.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--timeout-graceful-shutdown", "30"]
