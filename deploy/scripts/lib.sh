#!/usr/bin/env bash
# Shared helpers for the host-side scripts. Source it; do not run it.
# Every path and command can be overridden by the environment, which is how tests drive the
# scripts without AWS or Docker.
set -Eeuo pipefail

HOST_ENV=${HOST_ENV:-/etc/aushadhi/host.env}
# shellcheck disable=SC1090
[ -f "$HOST_ENV" ] && . "$HOST_ENV"
: "${REPO_DIR:=/opt/aushadhi/repo}"
: "${DATA_DIR:=/var/lib/aushadhi}"
: "${SECRETS_DIR:=/run/aushadhi}"
: "${PARAM_PATH:=/aushadhi/prod}"
: "${AWS_REGION:=ap-south-1}"
: "${AWS_CMD:=aws}"
: "${COMPOSE_EXTRA:=}"
export AWS_REGION DATA_DIR SECRETS_DIR

log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }

aws_() { $AWS_CMD --region "$AWS_REGION" "$@"; }

# The stack, exactly as deploy/compose.prod.yml describes it, for the release on disk.
compose() {
  # shellcheck disable=SC2086  # COMPOSE_EXTRA is deliberately word-split ("-f file")
  docker compose -p aushadhi -f "$REPO_DIR/deploy/compose.prod.yml" $COMPOSE_EXTRA \
    --env-file "$DATA_DIR/deploy/release.env" "$@"
}

# Publish custom CloudWatch metrics. Never fatal: monitoring must not break the thing monitored.
put_metric() {  # put_metric Name Value [Unit]
  [ "${METRICS:-on}" = on ] || return 0
  aws_ cloudwatch put-metric-data --namespace Aushadhi --metric-data \
    "MetricName=$1,Value=$2,Unit=${3:-Count},Dimensions=[{Name=Environment,Value=prod}]" \
    2>/dev/null || log "warning: could not publish metric $1"
}
