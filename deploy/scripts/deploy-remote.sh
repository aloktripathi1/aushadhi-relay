#!/usr/bin/env bash
# Deploy a release to the instance through SSM Run Command: no SSH, no open port. Run on YOUR
# machine (or let the approved GitHub workflow do it). Waits for the result and prints it.
#
#   deploy-remote.sh --instance i-0123... --sha <40-hex commit> --image ghcr.io/OWNER/REPO@sha256:<digest>
#   deploy-remote.sh --instance i-0123... --reconcile        re-apply the current release (new config)
#   options: --region ap-south-1   --timeout 600
set -Eeuo pipefail

REGION=ap-south-1
TIMEOUT=600
INSTANCE="" SHA="" IMAGE="" RECONCILE=0
AWS=${AWS_CMD:-aws}
die() { echo "ERROR: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case $1 in
    --instance) INSTANCE=${2:?}; shift 2 ;;
    --sha) SHA=${2:?}; shift 2 ;;
    --image) IMAGE=${2:?}; shift 2 ;;
    --region) REGION=${2:?}; shift 2 ;;
    --timeout) TIMEOUT=${2:?}; shift 2 ;;
    --reconcile) RECONCILE=1; shift ;;
    -h | --help) sed -n '2,9p' "$0"; exit 0 ;;
    *) die "unknown option: $1" ;;
  esac
done
[[ $INSTANCE =~ ^i-[0-9a-f]{8,17}$ ]] || die "--instance must look like i-0123456789abcdef0"
[[ $TIMEOUT =~ ^[0-9]+$ ]] || die "--timeout must be a number of seconds"
if [ "$RECONCILE" = 1 ]; then
  cmd="/usr/local/bin/aushadhi-deploy --reconcile"
else
  [[ $SHA =~ ^[0-9a-f]{40}$ ]] || die "--sha must be the full 40-character commit id"
  [[ $IMAGE =~ ^[a-z0-9._:/-]+@sha256:[0-9a-f]{64}$ ]] || die "--image must be pinned by digest (repo@sha256:...)"
  cmd="/usr/local/bin/aushadhi-deploy $SHA $IMAGE"
fi

aws_() { $AWS --region "$REGION" "$@"; }
params=$(jq -nc --arg c "$cmd" --arg t "$TIMEOUT" '{commands: [$c], executionTimeout: [$t]}')
id=$(aws_ ssm send-command --instance-ids "$INSTANCE" --document-name AWS-RunShellScript \
  --comment "aushadhi deploy" --parameters "$params" --query Command.CommandId --output text) \
  || die "could not send the command (is the instance online in Systems Manager?)"
echo "command $id sent; waiting..." >&2

deadline=$(( $(date +%s) + TIMEOUT + 60 ))
status=Pending
inv='{}'
while [ "$(date +%s)" -lt "$deadline" ]; do
  sleep "${POLL_SECONDS:-5}"
  inv=$(aws_ ssm get-command-invocation --command-id "$id" --instance-id "$INSTANCE" --output json 2>/dev/null) || continue
  status=$(jq -r .Status <<<"$inv")
  case $status in Success | Failed | TimedOut | Cancelled) break ;; esac
done
echo "----- output" >&2
jq -r '.StandardOutputContent, .StandardErrorContent' <<<"$inv" >&2
echo "----- status: $status" >&2
[ "$status" = Success ]
