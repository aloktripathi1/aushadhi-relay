#!/usr/bin/env bash
# Load the busier demo district on the live server (D-062, D-065). Run on YOUR machine with your
# own AWS login; no SSH and no open port. It needs permission to run commands on the instance and to
# write the SIMULATED_NOW parameter, which the GitHub deploy role deliberately does not have.
#
#   reseed-demo-remote.sh --instance i-0123... [--region ap-south-1] [--week 31] [--cases 10] [--yes]
#
# Steps: (1) on the host: back up, reseed; (2) set /aushadhi/prod/app/SIMULATED_NOW to the value the
# seeder printed; (3) re-apply the release so the app restarts with that clock.
# Deploy a build that contains this script and --demo-reset FIRST (the normal Deploy workflow).
set -Eeuo pipefail

REGION=ap-south-1 WEEK=31 CASES=10 TIMEOUT=900 INSTANCE="" YES=0
PARAM=${PARAM:-/aushadhi/prod/app/SIMULATED_NOW}
AWS=${AWS_CMD:-aws}
die() { echo "ERROR: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case $1 in
    --instance) INSTANCE=${2:?}; shift 2 ;;
    --region) REGION=${2:?}; shift 2 ;;
    --week) WEEK=${2:?}; shift 2 ;;
    --cases) CASES=${2:?}; shift 2 ;;
    --yes) YES=1; shift ;;
    -h | --help) sed -n '2,11p' "$0"; exit 0 ;;
    *) die "unknown option: $1" ;;
  esac
done
[[ $INSTANCE =~ ^i-[0-9a-f]{8,17}$ ]] || die "--instance must look like i-0123456789abcdef0"
[[ $WEEK =~ ^[0-9]+$ && $CASES =~ ^[0-9]+$ ]] || die "--week and --cases must be numbers"

if [ "$YES" != 1 ]; then
  echo "This replaces the simulated district and its cases on $INSTANCE with week $WEEK and $CASES demo cases." >&2
  echo "A backup is taken first. Sign-in grants are kept. Type 'yes' to go on:" >&2
  read -r answer
  [ "$answer" = yes ] || die "stopped; nothing was changed"
fi

aws_() { $AWS --region "$REGION" "$@"; }
run_on_host() {  # run_on_host COMMAND -> prints its output, fails unless it succeeded
  local params id deadline status inv
  params=$(jq -nc --arg c "$1" --arg t "$TIMEOUT" '{commands: [$c], executionTimeout: [$t]}')
  id=$(aws_ ssm send-command --instance-ids "$INSTANCE" --document-name AWS-RunShellScript \
    --comment "aushadhi reseed demo" --parameters "$params" --query Command.CommandId --output text) \
    || die "could not send the command (is the instance online in Systems Manager?)"
  deadline=$(( $(date +%s) + TIMEOUT + 60 )); status=Pending; inv='{}'
  while [ "$(date +%s)" -lt "$deadline" ]; do
    sleep "${POLL_SECONDS:-5}"
    inv=$(aws_ ssm get-command-invocation --command-id "$id" --instance-id "$INSTANCE" --output json 2>/dev/null) || continue
    status=$(jq -r .Status <<<"$inv")
    case $status in Success | Failed | TimedOut | Cancelled) break ;; esac
  done
  jq -r '.StandardErrorContent' <<<"$inv" >&2
  [ "$status" = Success ] || die "command ended with status $status"
  jq -r '.StandardOutputContent' <<<"$inv"
}

echo "1/3 reseeding on the host (backup first)..." >&2
out=$(run_on_host "/opt/aushadhi/repo/deploy/scripts/reseed-demo.sh --week $WEEK --cases $CASES")
now=$(printf '%s\n' "$out" | sed -n 's/^SIMULATED_NOW=//p' | tail -n 1)
[[ $now =~ ^[0-9T:+.-]+$ ]] || die "the host did not report a SIMULATED_NOW; output was: $out"

echo "2/3 setting $PARAM to $now ..." >&2
aws_ ssm put-parameter --name "$PARAM" --type SecureString --overwrite --value "$now" >/dev/null

echo "3/3 re-applying the release so the app restarts with the new clock..." >&2
run_on_host "/usr/local/bin/aushadhi-deploy --reconcile" >&2
echo "done. Open the site and sign in as the district officer." >&2
