#!/usr/bin/env bash
# Turn SSM Parameter Store values into the env files the containers read, on tmpfs.
#   /aushadhi/prod/app/NAME   -> app.env      (the API and migrations)
#   /aushadhi/prod/db/NAME    -> db.env       (PostgreSQL only)
#   /aushadhi/prod/edge/NAME  -> caddy.env    (the reverse proxy only)
# Each container sees only its own group. Names are allow-listed, values are checked, and
# nothing is ever printed. Source it, then call `render_env`.
# shellcheck source=lib.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/lib.sh"

declare -A ALLOWED=(
  [app]="SECRET_KEY DEMO_PASSWORD OPENROUTER_API_KEY DEMO_MODE LLM_MODE AGENTS_ENABLED AGENT_ENGINE LLM_BUDGET_USD SIMULATED_NOW TOKEN_TTL_MINUTES GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET PUBLIC_BASE_URL BOOTSTRAP_ADMIN_EMAILS ALLOW_PUBLIC_LIVE_LLM RATE_LIMIT_PER_MINUTE RATE_LIMIT_WRITE_PER_MINUTE RATE_LIMIT_LOGIN_PER_MINUTE"
  [db]="POSTGRES_PASSWORD"
  [edge]="SITE_ADDRESS ACME_EMAIL"
)

render_env() {
  local json out group key b64 value file n=0
  json=$(aws_ ssm get-parameters-by-path --path "$PARAM_PATH" --recursive --with-decryption \
    --output json) || die "could not read parameters under $PARAM_PATH"
  umask 077
  install -d -m 700 "$SECRETS_DIR"
  out=$(mktemp -d "$SECRETS_DIR/.render.XXXXXX")
  : >"$out/app.env" && : >"$out/db.env" && : >"$out/caddy.env"

  while IFS=$'\t' read -r group key b64; do
    [ -n "$group" ] || continue
    if [[ -z "${ALLOWED[$group]:-}" ]] || [[ " ${ALLOWED[$group]} " != *" $key "* ]]; then
      log "ignoring unknown parameter $group/$key"
      continue
    fi
    value=$(printf '%s' "$b64" | base64 -d)
    case "$value" in
      *$'\n'* | *$'\r'*) rm -rf "$out"; die "parameter $group/$key contains a line break" ;;
    esac
    [ -n "$value" ] || { rm -rf "$out"; die "parameter $group/$key is empty"; }
    file=$out/app.env
    [ "$group" = db ] && file=$out/db.env
    [ "$group" = edge ] && file=$out/caddy.env
    printf '%s=%s\n' "$key" "$value" >>"$file"
    n=$((n + 1))
  done < <(jq -r --arg p "$PARAM_PATH/" '
      .Parameters[] | (.Name | ltrimstr($p) | split("/")) as $s
      | select(($s | length) == 2) | "\($s[0])\t\($s[1])\t\(.Value | @base64)"' <<<"$json")

  require "$out/app.env" SECRET_KEY
  require "$out/db.env" POSTGRES_PASSWORD
  require "$out/caddy.env" SITE_ADDRESS
  require "$out/caddy.env" ACME_EMAIL
  local pw
  pw=$(sed -n 's/^POSTGRES_PASSWORD=//p' "$out/db.env")
  [[ $pw =~ ^[A-Za-z0-9_-]{20,}$ ]] \
    || { rm -rf "$out"; die "POSTGRES_PASSWORD must be 20+ URL-safe characters (letters, digits, - _)"; }
  printf 'DATABASE_URL=postgresql+psycopg://relay:%s@db:5432/relay\n' "$pw" >>"$out/app.env"

  # remember the public name for the health beat, which must work after a reboot
  install -d -m 755 "$DATA_DIR/deploy"
  sed -n 's/^SITE_ADDRESS=//p' "$out/caddy.env" >"$DATA_DIR/deploy/site_address"

  for f in app.env db.env caddy.env; do mv -f "$out/$f" "$SECRETS_DIR/$f"; done
  rmdir "$out"
  log "rendered $n parameters into $SECRETS_DIR"
}

require() {  # require FILE NAME
  grep -q "^$2=" "$1" || { log "ERROR: required parameter $2 is missing (see put-secrets.sh)"; exit 1; }
}
