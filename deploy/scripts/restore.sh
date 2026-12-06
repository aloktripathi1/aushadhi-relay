#!/usr/bin/env bash
# Restore a backup. By default only PROVES it: restores into a scratch database, reports what is
# in it, drops it. Replacing the live database needs --replace-live-data.
#   restore.sh <s3-key | local-file>
#   restore.sh <s3-key | local-file> --replace-live-data
# shellcheck source=lib.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/lib.sh"

src=${1:-}
[ -n "$src" ] || die "usage: restore.sh <s3 key (db/daily/relay-...dump) | file> [--replace-live-data]"
live=0
if [ "${2:-}" = --replace-live-data ]; then live=1; elif [ -n "${2:-}" ]; then die "unknown option ${2}"; fi
: "${PG_USER:=relay}"
: "${LIVE_DB:=relay}"
: "${DB_EXEC=compose exec -T db}"      # empty in tests that talk to a local server
: "${FETCH_CMD:=aws_ s3 cp \"s3://\$BACKUP_BUCKET/\$src\" \"\$file\" --only-show-errors}"
: "${APP_STOP:=compose stop app caddy}"
: "${APP_START:=compose up -d --wait}"

# shellcheck disable=SC2086  # DB_EXEC is a command prefix
sql() { $DB_EXEC psql -v ON_ERROR_STOP=1 -X -q -U "$PG_USER" -d "$1" "${@:2}"; }
# shellcheck disable=SC2086
restore_into() { $DB_EXEC pg_restore -U "$PG_USER" -d "$1" --no-owner --exit-on-error; }

umask 077
install -d -m 700 "$DATA_DIR/backup"
file=$src
if [ ! -f "$src" ]; then
  [[ $src =~ ^db/(daily|monthly|pre-deploy|pre-restore)/relay-[0-9TZ]+\.dump$ ]] || die "not a backup key: $src"
  : "${BACKUP_BUCKET:?BACKUP_BUCKET must be set}"
  file=$(mktemp "$DATA_DIR/backup/restore.XXXXXX")
  trap 'rm -f "$file"' EXIT
  eval "$FETCH_CMD" || die "could not download $src"
fi
[ -s "$file" ] || die "the backup file is empty"

scratch=relay_restore_check
report() {  # report DB
  log "schema revision: $(sql "$1" -Atc 'SELECT version_num FROM alembic_version')"
  for t in facility medicine shortage_case case_event; do
    log "rows in $t: $(sql "$1" -Atc "SELECT count(*) FROM $t")"
  done
}

sql postgres -c "DROP DATABASE IF EXISTS $scratch" -c "CREATE DATABASE $scratch"
trap 'sql postgres -c "DROP DATABASE IF EXISTS '"$scratch"'" >/dev/null 2>&1 || true; [ "$file" = "$src" ] || rm -f "$file"' EXIT
restore_into "$scratch" <"$file" || die "the backup does not restore cleanly"
report "$scratch"
if [ "$live" = 0 ]; then
  log "backup restores cleanly (proof only; the live database was not touched). Use --replace-live-data to replace it"
  exit 0
fi

log "REPLACING the live database from $src"
BACKUP_BUCKET=${BACKUP_BUCKET:-} "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/backup.sh" pre-restore || die "could not take a safety backup first; aborting"
eval "$APP_STOP"
sql postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$LIVE_DB' AND pid <> pg_backend_pid()" >/dev/null
sql postgres -c "DROP DATABASE $LIVE_DB" -c "CREATE DATABASE $LIVE_DB OWNER $PG_USER"
restore_into "$LIVE_DB" <"$file" || die "restore into the live database failed; the safety backup is in S3 (db/pre-restore/)"
report "$LIVE_DB"
eval "$APP_START"
log "restored; the site is back up"
