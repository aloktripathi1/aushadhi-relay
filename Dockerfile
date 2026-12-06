# syntax=docker/dockerfile:1.7
# Aushadhi Relay: one image for the API/console and its one-off jobs (migrations, seeding).
# Built once in CI and deployed by digest (D-045). Runs as a non-root user on a read-only root.
ARG PYTHON_IMAGE=python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3

# ---------------------------------------------------------------- build: dependencies + wheel
FROM ${PYTHON_IMAGE} AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv PIP_DISABLE_PIP_VERSION_CHECK=1
# Optional build secret `cabundle`: a corporate or sandbox proxy's CA, used for these steps only.
# CI does not pass it. Never disable TLS verification instead.
RUN --mount=type=secret,id=cabundle,required=false \
    if [ -s /run/secrets/cabundle ]; then export SSL_CERT_FILE=/run/secrets/cabundle PIP_CERT=/run/secrets/cabundle; fi \
 && pip install --no-cache-dir uv==0.11.32
WORKDIR /src
# Dependencies first: this layer is reused until pyproject.toml or uv.lock change.
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN --mount=type=secret,id=cabundle,required=false \
    if [ -s /run/secrets/cabundle ]; then export SSL_CERT_FILE=/run/secrets/cabundle; fi \
 && uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN --mount=type=secret,id=cabundle,required=false \
    if [ -s /run/secrets/cabundle ]; then export SSL_CERT_FILE=/run/secrets/cabundle; fi \
 && uv sync --frozen --no-dev --no-editable

# ---------------------------------------------------------------- runtime: nothing but the venv
FROM ${PYTHON_IMAGE} AS runtime
ARG BUILD_SHA=dev
ARG SOURCE_URL=https://github.com/aloktripathi1/aushadhi-relay
LABEL org.opencontainers.image.title="aushadhi-relay" \
      org.opencontainers.image.description="Decision support for medicine shortages (synthetic data only)" \
      org.opencontainers.image.source="${SOURCE_URL}" \
      org.opencontainers.image.revision="${BUILD_SHA}" \
      org.opencontainers.image.licenses="Apache-2.0"
# Security fixes released since the pinned base image was built, and no package manager left for
# an attacker to use: the venv below is all the app needs, so pip and setuptools go.
# OS_UPGRADE=skip exists only for machines that cannot reach the Debian mirrors (CI never skips it,
# and a failed update is an error, not a warning).
ARG OS_UPGRADE=required
RUN if [ "$OS_UPGRADE" = required ]; then \
      apt-get -o APT::Update::Error-Mode=any update \
      && apt-get upgrade -y --no-install-recommends \
      && apt-get clean \
      && rm -rf /var/lib/apt/lists/*; \
    fi \
 && python -m pip uninstall -y pip setuptools wheel
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY alembic.ini ./
COPY migrations ./migrations
COPY cassettes ./cassettes
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=random \
    API_HOST=0.0.0.0 API_PORT=8000 BUILD_SHA=${BUILD_SHA}
USER 10001:10001
EXPOSE 8000
# Ready means the database answers and the schema is current, not merely "the process is up".
HEALTHCHECK --interval=15s --timeout=4s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/readyz', timeout=3)"]
CMD ["python", "-m", "aushadhi_relay.api"]
