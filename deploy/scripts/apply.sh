#!/usr/bin/env bash
# Apply a release on this host: back up, render secrets, pull by digest, start, verify, roll back.
#   apply.sh <registry/repo@sha256:digest>   deploy a new image
#   apply.sh --reconcile                     re-apply the current image (new config, or after reboot)
# Run through `aushadhi-deploy`, which first checks out the matching deploy files.
# shellcheck source=render-env.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/render-env.sh"

: "${IMAGE_REPO:?IMAGE_REPO must be set in $HOST_ENV}"
: "${WAIT_SECONDS:=120}"
mode=deploy
case "${1:-}" in
  --reconcile) mode=reconcile ;;
  "") die "usage: apply.sh <image@sha256:digest> | --reconcile" ;;
  *) image=$1 ;;
esac

# Never run on the root disk: if the data volume is not mounted, a fresh empty database would
# silently start there and the real one would look "lost".
if [ "${REQUIRE_MOUNT:-1}" = 1 ] && ! mountpoint -q "$DATA_DIR"; then
  die "$DATA_DIR is not a mounted volume"
fi
install -d -m 755 "$DATA_DIR/deploy"
exec 9>"$DATA_DIR/deploy/lock"
flock -n 9 || die "another deploy is running"
release=$DATA_DIR/deploy/release.env
previous=$DATA_DIR/deploy/previous.env

write_release() {  # write_release IMAGE
  {
    printf 'IMAGE=%s\n' "$1"
    printf 'AWS_REGION=%s\nLOG_GROUP=%s\nDATA_DIR=%s\nSECRETS_DIR=%s\n' \
      "$AWS_REGION" "${LOG_GROUP:-/aushadhi/prod}" "$DATA_DIR" "$SECRETS_DIR"
  } >"$release.tmp" && mv -f "$release.tmp" "$release"
}
current_image() { sed -n 's/^IMAGE=//p' "$release" 2>/dev/null || true; }
up() { compose up -d --remove-orphans --wait --wait-timeout "$WAIT_SECONDS"; }
# The public demo needs a district to look at. Seeding is a no-op once data exists and can never
# reset (the CLI refuses --reset when ENVIRONMENT=production).
seed_demo() {
  [ -n "${SEED_SCENARIO:-}" ] || return 0
  compose run --rm --no-deps app python -m aushadhi_relay.synth seed \
    --scenario "$SEED_SCENARIO" --if-empty >&2 || log "warning: could not seed the demo district"
}

if [ "$mode" = reconcile ]; then
  [ -f "$release" ] || die "nothing has been deployed yet"
  render_env
  up
  seed_demo
  log "reconciled $(current_image)"
  exit 0
fi

# Only our own images, only by digest: a tag can move; a digest cannot.
[[ $image == "$IMAGE_REPO@sha256:"* ]] || die "image must come from $IMAGE_REPO"
[[ $image =~ ^[a-z0-9._:/-]+@sha256:[0-9a-f]{64}$ ]] || die "image must be pinned by digest"

old=$(current_image)
render_env
log "pulling $image"
docker pull --quiet "$image" >/dev/null || die "could not pull $image"

if [ -n "$old" ] && [ "${SKIP_BACKUP:-0}" != 1 ]; then
  log "backing up before the change"
  "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/backup.sh" pre-deploy || die "pre-deploy backup failed; nothing changed"
fi

[ -f "$release" ] && cp -f "$release" "$previous"
write_release "$image"
log "starting $image"
if up; then
  seed_demo
  log "deployed $image"
  docker image prune -af --filter "until=168h" >/dev/null 2>&1 || true
  exit 0
fi

log "deploy did not become healthy"
if [ -n "$old" ]; then
  write_release "$old"
  if up; then die "rolled back to $old (the database is NOT rolled back; see the runbook)"; fi
  die "rollback to $old also failed; the site is down. Follow the runbook"
fi
die "first deploy failed and there is no earlier release to return to"
