#!/usr/bin/env bash
# Weekly, in the quiet window: reboot only if an automatic security update needs it, and never
# in the middle of a deploy. The stack comes back by itself (restart policy + reconcile unit).
# shellcheck source=lib.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/lib.sh"

install -d -m 755 "$DATA_DIR/deploy"
exec 9>"$DATA_DIR/deploy/lock"
flock -n 9 || { log "a deploy is running; not rebooting"; exit 0; }
if dnf needs-restarting -r >/dev/null 2>&1; then
  log "no reboot needed"
  exit 0
fi
log "rebooting to finish applying updates"
systemctl reboot
