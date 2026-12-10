#!/usr/bin/env bash
# Rehearse a production deploy on this machine with Docker only (no AWS, no TLS, no real secrets):
# a local registry, the real apply.sh, the real compose stack, a bad release that must roll back,
# a backup and a restore proof. Used by CI and before every infrastructure change.
#   deploy/scripts/smoke.sh [image-tag]     (default: build ./Dockerfile as aushadhi-relay:smoke)
# All containers and volumes are removed at the end; the small scratch directory is left in $TMPDIR.
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ROOT=$PWD
PORT=${SMOKE_PORT:-18080}
REG_PORT=${REG_PORT:-15000}
WORK=$(mktemp -d)
FAIL=0
step() { printf '\n== %s\n' "$*"; }
ok() { printf '   ok   %s\n' "$*"; }
bad() { printf '   FAIL %s\n' "$*"; FAIL=1; }
check() { if "${@:2}" >/dev/null 2>&1; then ok "$1"; else bad "$1"; fi; }
# Like check, but allows up to 20 s for the proxy to answer again after a container swap, as the
# production deploy workflow does when it polls /health. It still fails if the site never returns.
check_wait() { local i; for i in $(seq 1 20); do "${@:2}" >/dev/null 2>&1 && { ok "$1"; return; }; sleep 1; done; bad "$1"; }

# shellcheck disable=SC2329  # invoked by the EXIT trap
cleanup() {
  set +e
  if [ -f "$WORK/data/deploy/release.env" ]; then
    DATA_DIR=$WORK/data SECRETS_DIR=$WORK/run REPO_DIR=$ROOT HOST_ENV=$WORK/host.env \
      COMPOSE_EXTRA="-f $ROOT/deploy/compose.smoke.yml" \
      bash -c '. deploy/scripts/lib.sh; compose down -v --remove-orphans' >/dev/null 2>&1
  fi
  docker rm -f smoke-registry >/dev/null 2>&1
}
trap cleanup EXIT

push() {  # push LOCAL_TAG REMOTE_TAG -> prints the digest
  docker tag "$1" "$REPO:$2"
  docker push "$REPO:$2" 2>&1 | sed -n 's/.*digest: \(sha256:[0-9a-f]*\).*/\1/p' | head -1
}

step "build the image and put it in a local registry (so it has a real digest)"
docker rm -f smoke-registry >/dev/null 2>&1 || true
docker run -d --name smoke-registry -p "$REG_PORT:5000" registry:2 >/dev/null
IMAGE_LOCAL=${1:-}
if [ -z "$IMAGE_LOCAL" ]; then
  build_args=(--build-arg BUILD_SHA=smoke)
  # a sandbox behind a TLS-inspecting proxy: trust its CA for the build and skip the OS upgrade
  # (the Debian mirrors are not reachable there); CI does neither
  if [ -f /root/.ccr/ca-bundle.crt ]; then
    build_args+=(--secret "id=cabundle,src=/root/.ccr/ca-bundle.crt" --build-arg OS_UPGRADE=skip)
  fi
  docker build -q -t aushadhi-relay:smoke "${build_args[@]}" . >/dev/null
  IMAGE_LOCAL=aushadhi-relay:smoke
fi
REPO=localhost:$REG_PORT/aushadhi-relay
good=$(push "$IMAGE_LOCAL" good)
[ -n "$good" ] || { echo "could not push to the local registry"; exit 1; }
# a release that can never become ready: the process exits at once
printf 'FROM %s\nCMD ["python","-c","import sys; sys.exit(3)"]\nHEALTHCHECK NONE\n' "$IMAGE_LOCAL" |
  docker build -q -t aushadhi-relay:smoke-bad - >/dev/null
bad_digest=$(push aushadhi-relay:smoke-bad bad)
ok "good=$good"

step "a fake host: aws stub, host.env, parameters"
mkdir -p "$WORK/data/deploy"
cat >"$WORK/aws" <<'STUB'
#!/usr/bin/env bash
case "$*" in *"ssm get-parameters-by-path"*) cat "$STUB_PARAMS" ;; *) exit 0 ;; esac
STUB
chmod +x "$WORK/aws"
pw=$(openssl rand -hex 16)
cat >"$WORK/params.json" <<JSON
{"Parameters":[
 {"Name":"/aushadhi/prod/app/SECRET_KEY","Value":"$(openssl rand -hex 32)"},
 {"Name":"/aushadhi/prod/app/DEMO_MODE","Value":"true"},
 {"Name":"/aushadhi/prod/app/LLM_MODE","Value":"replay"},
 {"Name":"/aushadhi/prod/app/AGENTS_ENABLED","Value":"true"},
 {"Name":"/aushadhi/prod/app/SIMULATED_NOW","Value":"2026-12-01T08:00:00+00:00"},
 {"Name":"/aushadhi/prod/db/POSTGRES_PASSWORD","Value":"$pw"},
 {"Name":"/aushadhi/prod/edge/SITE_ADDRESS","Value":":80"},
 {"Name":"/aushadhi/prod/edge/ACME_EMAIL","Value":"ops@example.org"}]}
JSON
cat >"$WORK/host.env" <<EOF
IMAGE_REPO=$REPO
BACKUP_BUCKET=smoke-bucket
LOG_GROUP=/aushadhi/smoke
SEED_SCENARIO=s09-note-reserves-stock
EOF
export HOST_ENV=$WORK/host.env DATA_DIR=$WORK/data SECRETS_DIR=$WORK/run REPO_DIR=$ROOT
export REQUIRE_MOUNT=0 AWS_CMD=$WORK/aws STUB_PARAMS=$WORK/params.json METRICS=off WAIT_SECONDS=90
export COMPOSE_EXTRA="-f $ROOT/deploy/compose.smoke.yml" SMOKE_PORT=$PORT
export UPLOAD_DIR=$WORK/bucket
# shellcheck disable=SC2016  # expanded later, by the script under test
export UPLOAD_CMD='mkdir -p "$UPLOAD_DIR/$(dirname "$key")" && cp "$file" "$UPLOAD_DIR/$key"'
# shellcheck disable=SC2016
export FETCH_CMD='cp "$UPLOAD_DIR/$src" "$file"'

step "first deploy"
bash deploy/scripts/apply.sh "$REPO@$good"
URL=http://127.0.0.1:$PORT
check "readyz through the proxy" curl -fsS "$URL/readyz"
check "health reports the build" bash -c "curl -fsS $URL/health | grep -q '\"build\":\"smoke\"'"
check "demo district was seeded" bash -c "curl -fsS $URL/auth/personas | grep -q u-district"
check "console is served" bash -c "curl -fsS $URL/ui/ | grep -q 'Aushadhi Relay'"
check "API docs are off in production" bash -c "[ \$(curl -s -o /dev/null -w '%{http_code}' $URL/docs) = 404 ]"
check "security headers present" bash -c "curl -sI $URL/health | grep -qi '^content-security-policy:'"
check "no server banner" bash -c "! curl -sI $URL/health | grep -qi '^server:.*uvicorn'"
check "app runs as non-root" bash -c "[ \$(docker exec aushadhi-app-1 id -u) = 10001 ]"
check "root filesystem is read-only" bash -c "! docker exec aushadhi-app-1 sh -c 'touch /app/x' 2>/dev/null"
check "db has no route to the internet" bash -c "! docker exec aushadhi-db-1 sh -c 'wget -q -T 3 -O- https://example.com' 2>/dev/null"
check "the proxy never sees app secrets" bash -c "! docker exec aushadhi-caddy-1 env | grep -q SECRET_KEY"
check "the database never sees app secrets" bash -c "! docker exec aushadhi-db-1 env | grep -q SECRET_KEY"
token=$(curl -fsS -X POST "$URL/auth/login" -H 'content-type: application/json' -d '{"user_id":"u-district"}' | jq -r .token || true)
check "sign in works" test -n "$token"
check "the district has facilities" bash -c "[ \$(curl -fsS $URL/facilities -H 'authorization: Bearer $token' | jq length) -gt 5 ]"

step "rate limiting at the app, behind the proxy, per real client"
codes=$(for _ in $(seq 1 40); do curl -s -o /dev/null -w '%{http_code}\n' -X POST "$URL/auth/login" -H 'content-type: application/json' -d '{"user_id":"u-district"}'; done | sort | uniq -c | tr -s ' ' | tr '\n' ';')
echo "   login x40 -> $codes"
check "sign-ins are throttled with 429" bash -c "echo '$codes' | grep -q ' 429'"
check "health stays reachable while throttled" curl -fsS "$URL/healthz"

step "backup and restore proof against the real database container"
bash deploy/scripts/backup.sh daily
check "a daily backup landed" bash -c "ls $WORK/bucket/db/daily/relay-*.dump"
dumps=("$WORK"/bucket/db/daily/relay-*.dump)
key=${dumps[0]#"$WORK"/bucket/}
bash deploy/scripts/restore.sh "$key" 2>&1 | tail -8
check "no scratch database is left behind" bash -c "docker exec aushadhi-db-1 psql -U relay -d postgres -Atc \"select count(*) from pg_database where datname='relay_restore_check'\" | grep -q '^0$'"

step "a bad release must roll back by itself"
if WAIT_SECONDS=40 bash deploy/scripts/apply.sh "$REPO@$bad_digest"; then bad "the bad release was accepted"; else ok "the bad release was rejected"; fi
check_wait "site still answers after rollback" curl -fsS "$URL/readyz"
check "release.env is back on the good image" grep -q "$good" "$WORK/data/deploy/release.env"
check "a pre-deploy backup was taken" bash -c "ls $WORK/bucket/db/pre-deploy/relay-*.dump"

step "reconcile (config change or reboot) and refuse unsafe images"
bash deploy/scripts/apply.sh --reconcile
check "still ready after reconcile" curl -fsS "$URL/readyz"
if bash deploy/scripts/apply.sh "$REPO:good" 2>/dev/null; then bad "a tag was accepted"; else ok "a tag-only image is refused"; fi

step "a restart keeps the data"
compose_cmd() { bash -c '. deploy/scripts/lib.sh; compose "$@"' _ "$@"; }
compose_cmd restart app >/dev/null 2>&1 || true
sleep 5
check_wait "ready again after restart" curl -fsS "$URL/readyz"
check "data survived the restart" bash -c "[ \$(curl -fsS $URL/facilities -H 'authorization: Bearer $token' | jq length) -gt 5 ]"

echo
if [ "$FAIL" = 0 ]; then echo "SMOKE: all checks passed"; else echo "SMOKE: FAILED"; fi
exit "$FAIL"
