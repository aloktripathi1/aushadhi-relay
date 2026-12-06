#!/usr/bin/env bash
# Set up the instance (Amazon Linux 2023, arm64). Runs once from user data and is safe to run again.
#   bootstrap-host.sh            everything
#   bootstrap-host.sh --refresh  only re-install our scripts, units and agent config (after a deploy)
# Inputs come from /etc/aushadhi/host.env, written by Terraform's user data.
set -Eeuo pipefail

HOST_ENV=${HOST_ENV:-/etc/aushadhi/host.env}
# shellcheck disable=SC1090
. "$HOST_ENV"
: "${REPO_DIR:=/opt/aushadhi/repo}"
: "${DATA_DIR:=/var/lib/aushadhi}"
: "${DATA_VOLUME_ID:?DATA_VOLUME_ID must be set in $HOST_ENV}"
COMPOSE_VERSION=v5.7.1
COMPOSE_SHA256=f2f49f903240895fa764c0dca3a14548b754ad9426f6b609ccaf55ec5a3aa2a5  # linux-aarch64

log() { printf '%s bootstrap: %s\n' "$(date -u +%FT%TZ)" "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }

install_packages() {
  dnf install -y docker git jq xfsprogs dnf-utils dnf-automatic amazon-cloudwatch-agent
}

install_compose() {
  local dest=/usr/local/lib/docker/cli-plugins/docker-compose tmp
  if [ -x "$dest" ] && "$dest" version 2>/dev/null | grep -q "${COMPOSE_VERSION#v}"; then return; fi
  tmp=$(mktemp)
  curl -fsSL -o "$tmp" \
    "https://github.com/docker/compose/releases/download/$COMPOSE_VERSION/docker-compose-linux-aarch64"
  echo "$COMPOSE_SHA256  $tmp" | sha256sum -c - >/dev/null || die "compose plugin checksum mismatch"
  install -D -m 755 "$tmp" "$dest"
  log "installed docker compose $COMPOSE_VERSION"
}

configure_docker() {
  install -d /etc/docker
  cat >/etc/docker/daemon.json <<'JSON'
{
  "live-restore": true,
  "userland-proxy": false,
  "log-driver": "local",
  "log-opts": {"max-size": "10m", "max-file": "3"}
}
JSON
  systemctl enable --now docker
}

mount_data_volume() {
  local dev uuid
  dev=/dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_${DATA_VOLUME_ID//-/}
  for _ in $(seq 1 180); do [ -b "$dev" ] && break; sleep 1; done
  [ -b "$dev" ] || die "data volume $DATA_VOLUME_ID is not attached"
  blkid "$dev" >/dev/null 2>&1 || { mkfs.xfs -L aushadhi-data "$dev"; log "formatted the new data volume"; }
  install -d "$DATA_DIR"
  uuid=$(blkid -s UUID -o value "$dev")
  grep -q "$uuid" /etc/fstab || echo "UUID=$uuid $DATA_DIR xfs defaults,noatime,nofail 0 2" >>/etc/fstab
  mountpoint -q "$DATA_DIR" || mount "$DATA_DIR"
  mountpoint -q "$DATA_DIR" || die "$DATA_DIR is not a mount point; refusing to continue on the root disk"
  install -d -m 755 "$DATA_DIR/pgdata" "$DATA_DIR/caddy" "$DATA_DIR/deploy"
  install -d -m 700 "$DATA_DIR/backup"
}

install_our_files() {
  local s=$REPO_DIR/deploy/scripts
  ln -sf "$s/aushadhi-deploy" /usr/local/bin/aushadhi-deploy
  ln -sf "$s/backup.sh" /usr/local/bin/aushadhi-backup
  ln -sf "$s/restore.sh" /usr/local/bin/aushadhi-restore
  ln -sf "$s/beat.sh" /usr/local/bin/aushadhi-beat
  ln -sf "$s/reboot-if-needed.sh" /usr/local/bin/aushadhi-reboot-if-needed
  install -m 644 "$REPO_DIR"/deploy/systemd/*.service "$REPO_DIR"/deploy/systemd/*.timer /etc/systemd/system/
  systemctl daemon-reload
  systemctl enable --now aushadhi-backup.timer aushadhi-beat.timer aushadhi-reboot.timer
  systemctl enable aushadhi-reconcile.service
}

configure_cloudwatch_agent() {
  install -d /opt/aws/amazon-cloudwatch-agent/etc
  install -m 644 "$REPO_DIR/deploy/cloudwatch-agent.json" \
    /opt/aws/amazon-cloudwatch-agent/etc/amazon-cloudwatch-agent.json
  /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl -a fetch-config -m ec2 \
    -c file:/opt/aws/amazon-cloudwatch-agent/etc/amazon-cloudwatch-agent.json -s >/dev/null
}

configure_updates() {
  # Security patches apply by themselves; a weekly timer reboots only when one needs it.
  sed -i 's/^upgrade_type.*/upgrade_type = security/; s/^apply_updates.*/apply_updates = yes/' \
    /etc/dnf/automatic.conf
  systemctl enable --now dnf-automatic.timer
}

if [ "${1:-}" = --refresh ]; then
  install_our_files
  configure_cloudwatch_agent
  exit 0
fi

install_packages
install_compose
configure_docker
mount_data_volume
install_our_files
configure_cloudwatch_agent
configure_updates
log "done. Next: put-secrets.sh from your machine, then deploy-remote.sh"
