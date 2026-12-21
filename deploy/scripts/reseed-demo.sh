#!/usr/bin/env bash
# Replace the simulated demo district with the busier one (D-062, D-065). Runs ON the host, through
# `reseed-demo-remote.sh`. It refuses unless the deployment is in demo mode, takes a backup first
# and stops if the backup fails, then clears and reloads only the simulated inventory and case
# tables. Sign-in grants and the AI call ledger are not touched. Prints the SIMULATED_NOW to use.
#   reseed-demo.sh [--week 31] [--cases 10] [--seed 7]
# shellcheck source=lib.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/lib.sh"

week=31 cases=10 seed=7
while [ $# -gt 0 ]; do
  case $1 in
    --week) week=${2:?}; shift 2 ;;
    --cases) cases=${2:?}; shift 2 ;;
    --seed) seed=${2:?}; shift 2 ;;
    *) die "unknown option: $1" ;;
  esac
done
for n in "$week" "$cases" "$seed"; do [[ $n =~ ^[0-9]+$ ]] || die "week, cases and seed must be numbers"; done

: "${SEED_CMD:=compose run --rm --no-deps app python -m aushadhi_relay.synth seed --reset --demo-reset --seed $seed --year-week $week --demo-cases $cases}"
[ -f "$DATA_DIR/deploy/release.env" ] || die "nothing has been deployed yet"

log "backing up before the reseed"
"$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/backup.sh" pre-deploy || die "backup failed; nothing was changed"

log "reseeding the demo district"
out=$(eval "$SEED_CMD") || die "the seed command failed; the backup taken just now holds the previous data"
printf '%s\n' "$out"
now=$(printf '%s\n' "$out" | sed -n 's/^set SIMULATED_NOW=//p' | tail -n 1)
[[ $now =~ ^[0-9T:+.-]+$ ]] || die "the seeder did not print a SIMULATED_NOW"
echo "SIMULATED_NOW=$now"
