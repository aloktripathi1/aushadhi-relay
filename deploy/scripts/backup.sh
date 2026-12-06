#!/usr/bin/env bash
# Dump the database, check the dump, copy it to the private backup bucket. Usage: backup.sh [daily|pre-deploy]
# Commands can be overridden (DUMP_CMD, VERIFY_CMD, UPLOAD_CMD) so tests need no Docker or AWS.
# shellcheck source=lib.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/lib.sh"

tag=${1:-daily}
[[ $tag =~ ^(daily|pre-deploy|pre-restore)$ ]] || die "unknown backup kind: $tag"
: "${BACKUP_BUCKET:?BACKUP_BUCKET must be set in $HOST_ENV}"
: "${DUMP_CMD:=compose exec -T db pg_dump -U relay -d relay --format=custom --no-owner}"
: "${VERIFY_CMD:=compose exec -T db pg_restore --list}"
: "${UPLOAD_CMD:=aws_ s3 cp \"\$file\" \"s3://$BACKUP_BUCKET/\$key\" --sse AES256 --only-show-errors}"
: "${MIN_BYTES:=8192}"

umask 077
install -d -m 700 "$DATA_DIR/backup"
file=$(mktemp "$DATA_DIR/backup/dump.XXXXXX")
trap 'rm -f "$file"' EXIT

stamp=$(date -u +%Y%m%dT%H%M%SZ)
log "dumping ($tag)"
eval "$DUMP_CMD" >"$file" || { put_metric BackupSuccess 0; die "pg_dump failed"; }
size=$(stat -c %s "$file")
[ "$size" -ge "$MIN_BYTES" ] || { put_metric BackupSuccess 0; die "dump is only $size bytes; refusing to keep it"; }
eval "$VERIFY_CMD" <"$file" >/dev/null || { put_metric BackupSuccess 0; die "the dump cannot be read back"; }

key="db/$tag/relay-$stamp.dump"
eval "$UPLOAD_CMD" || { put_metric BackupSuccess 0; die "upload failed"; }
if [ "$tag" = daily ] && [ "$(date -u +%d)" = 01 ]; then
  # shellcheck disable=SC2034  # $key is read by the eval'd upload command
  key="db/monthly/relay-$stamp.dump"
  eval "$UPLOAD_CMD" || log "warning: monthly copy failed"
fi
date +%s >"$DATA_DIR/last_backup_ok"
put_metric BackupSuccess 1
log "backup ok: $tag, $size bytes"
