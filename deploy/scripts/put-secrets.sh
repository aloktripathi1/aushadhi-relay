#!/usr/bin/env bash
# Create the secrets the instance reads from SSM Parameter Store (SecureString).
# Run this on YOUR machine with YOUR AWS login. Terraform never sees these values, so they are
# not in its state. Values are generated here or typed hidden: they never appear in arguments,
# shell history or output (they reach the AWS CLI through a file descriptor).
#
#   put-secrets.sh [--region ap-south-1] [--path /aushadhi/prod]
#                  [--demo-password]       ask for the shared sign-in password (private pilot)
#                  [--openrouter-key]      ask for the OpenRouter key (live or record mode only)
#                  [--google-client-secret] ask for the Google OAuth client secret (Google sign-in)
#                  [--rotate-secret-key]   replace SECRET_KEY: everyone is signed out
#
# SECRET_KEY and POSTGRES_PASSWORD are generated on the first run and kept afterwards. The
# database password cannot be rotated by changing the parameter alone: PostgreSQL stores it.
set -Eeuo pipefail

REGION=ap-south-1
PARAM_PATH=/aushadhi/prod
ASK_DEMO=0 ASK_KEY=0 ASK_GOOGLE=0 ROTATE=0
AWS=${AWS_CMD:-aws}
die() { echo "ERROR: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case $1 in
    --region) REGION=${2:?}; shift 2 ;;
    --path) PARAM_PATH=${2:?}; shift 2 ;;
    --demo-password) ASK_DEMO=1; shift ;;
    --openrouter-key) ASK_KEY=1; shift ;;
    --google-client-secret) ASK_GOOGLE=1; shift ;;
    --rotate-secret-key) ROTATE=1; shift ;;
    -h | --help) sed -n '2,16p' "$0"; exit 0 ;;
    *) die "unknown option: $1" ;;
  esac
done
[[ $PARAM_PATH =~ ^/[A-Za-z0-9/_-]+$ ]] || die "invalid --path"

# The instance reads /aushadhi/prod/<group>/NAME (see render-env.sh): the database password is
# for PostgreSQL only; everything else is for the app.
group_of() { [ "$1" = POSTGRES_PASSWORD ] && echo db || echo app; }

aws_() { $AWS --region "$REGION" "$@"; }
exists() { aws_ ssm get-parameter --name "$1" --query Parameter.Name --output text >/dev/null 2>&1; }

put() {  # put NAME OVERWRITE(0|1); the value arrives on file descriptor 3
  local flag=--no-overwrite
  [ "$2" = 1 ] && flag=--overwrite
  aws_ ssm put-parameter --name "$1" --type SecureString "$flag" --value file:///dev/fd/3 \
    --description "Aushadhi Relay secret (managed by put-secrets.sh)" >/dev/null
}

generate() {  # generate NAME BYTES: only if absent (or rotating)
  local name overwrite=0
  name=$PARAM_PATH/$(group_of "$1")/$1
  if exists "$name"; then
    if [ "$1" = SECRET_KEY ] && [ "$ROTATE" = 1 ]; then overwrite=1
    else echo "kept     $name"; return; fi
  fi
  put "$name" "$overwrite" 3< <(printf '%s' "$(openssl rand -hex "$2")")
  echo "created  $name"
}

prompt() {  # prompt NAME LABEL MINLEN
  local name a b
  name=$PARAM_PATH/$(group_of "$1")/$1
  read -rsp "$2: " a; echo >&2
  [ "${#a}" -ge "$3" ] || die "$1 must be at least $3 characters"
  if [ "$1" = DEMO_PASSWORD ]; then
    read -rsp "Again: " b; echo >&2
    [ "$a" = "$b" ] || die "the two entries differ"
  fi
  [[ $a != *$'\n'* ]] || die "no line breaks"
  put "$name" 1 3< <(printf '%s' "$a")
  echo "saved    $name"
}

generate SECRET_KEY 32
generate POSTGRES_PASSWORD 24
[ "$ASK_DEMO" = 0 ] || prompt DEMO_PASSWORD "Shared sign-in password (12+ characters)" 12
[ "$ASK_KEY" = 0 ] || prompt OPENROUTER_API_KEY "OpenRouter API key (input is hidden)" 20
[ "$ASK_GOOGLE" = 0 ] || prompt GOOGLE_CLIENT_SECRET "Google OAuth client secret (input is hidden)" 10
echo "done. Parameters under $PARAM_PATH are encrypted with the account's default SSM key."
