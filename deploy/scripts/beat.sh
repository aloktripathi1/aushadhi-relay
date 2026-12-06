#!/usr/bin/env bash
# Once a minute: is the public site answering, and how old is the last good backup? Both go to
# CloudWatch, where missing data counts as "down", so a dead host or a dead timer also alarms.
# shellcheck source=lib.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/lib.sh"

site=$(cat "$DATA_DIR/deploy/site_address" 2>/dev/null || true)
up=0
if [ -n "$site" ] && curl -fsS -m 5 -o /dev/null "${BEAT_URL:-https://$site}/readyz"; then up=1; fi

age=9999
if [ -f "$DATA_DIR/last_backup_ok" ]; then
  age=$(( ( $(date +%s) - $(cat "$DATA_DIR/last_backup_ok") ) / 3600 ))
fi
put_metric AppUp "$up"
put_metric BackupAgeHours "$age" None
[ "$up" = 1 ] || log "the site did not answer /readyz"
