#!/usr/bin/env bash
# Start/stop a throwaway local PostgreSQL for development and tests when Docker is unavailable.
# Usage: scripts/dev_postgres.sh start|stop|status
# Data lives outside the repo. Credentials are dev-only and match .env.example.
set -euo pipefail
PGBIN=$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)
DATA=${AR_PGDATA:-/tmp/aushadhi-pgdata}
PORT=${AR_PGPORT:-5432}
# Postgres refuses to run as root, so use the `postgres` OS user when we are root.
run() { if [ "$(id -u)" = 0 ]; then su postgres -c "$*"; else bash -c "$*"; fi; }

case "${1:-}" in
  start)
    if [ ! -d "$DATA" ]; then
      mkdir -p "$DATA"; [ "$(id -u)" = 0 ] && chown postgres:postgres "$DATA"
      run "$PGBIN/initdb -D $DATA -A trust -E UTF8 >/dev/null"
    fi
    run "$PGBIN/pg_ctl -D $DATA -o '-p $PORT -k /tmp' -l $DATA/server.log -w start" || true
    # idempotent role + databases
    PSQL="psql -h /tmp -p $PORT -U postgres"
    run "$PSQL -tc \"SELECT 1 FROM pg_roles WHERE rolname='relay'\" | grep -q 1 || $PSQL -c \"CREATE ROLE relay LOGIN SUPERUSER PASSWORD 'relay'\""
    for db in relay relay_test; do
      run "$PSQL -tc \"SELECT 1 FROM pg_database WHERE datname='$db'\" | grep -q 1 || $PSQL -c \"CREATE DATABASE $db OWNER relay\""
    done
    echo "postgres ready on localhost:$PORT (dbs: relay, relay_test; user/pass: relay/relay)";;
  stop)   run "$PGBIN/pg_ctl -D $DATA -m fast stop";;
  status) run "$PGBIN/pg_ctl -D $DATA status";;
  *) echo "usage: $0 start|stop|status"; exit 2;;
esac
