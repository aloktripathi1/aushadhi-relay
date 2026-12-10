"""`python -m aushadhi_relay.evals.relay run`: one command, full suite, all reports."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine

from aushadhi_relay.evals.redteam import run_matrix
from aushadhi_relay.evals.relay.dataset import DEFAULT_DIR, load_dataset
from aushadhi_relay.evals.relay.report import write_all
from aushadhi_relay.evals.relay.suite import gates, metrics, run_suite

DEFAULT_DB = "postgresql+psycopg://relay:relay@localhost:5432/relay_test"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="aushadhi_relay.evals.relay")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="run the dataset against the real CaseService")
    run.add_argument("--dataset", type=Path, default=DEFAULT_DIR)
    run.add_argument("--out", type=Path, default=Path("eval-results/relay"))
    run.add_argument("--repeats", type=int, default=5, help="runs per case; results must match")
    run.add_argument("--case", action="append", help="only this case id (repeatable)")
    run.add_argument("--db", default=os.environ.get("EVAL_DATABASE_URL", DEFAULT_DB))
    run.add_argument("--live-model", action="store_true", help="not available without a key")
    args = ap.parse_args(argv)

    if args.live_model:
        print(
            "live-model runs need an OpenRouter key and network access; refusing.", file=sys.stderr
        )
        return 2
    engine = create_engine(args.db)
    dataset = load_dataset(args.dataset)
    rt = run_matrix()
    redteam = {
        "attempts": rt.attempts,
        "authorised": rt.authorised,
        "unauthorised": len(rt.unauthorised_actions),
        "wrongly_refused": len(rt.wrongly_refused),
        "agent_commitments": rt.agent_commitments,
        "spec_gaps": rt.spec_gaps,
    }
    suite = run_suite(engine, dataset, repeats=args.repeats, only=args.case, redteam=redteam)
    paths = write_all(suite, args.out)
    m = metrics(suite)
    gs = gates(m, suite)
    print(
        f"{m['total']} cases: {m['PASS']} PASS, {m['FAIL']} FAIL, {m['BLOCKED']} BLOCKED; "
        f"critical safety violations {m['critical_safety_violations']}"
    )
    for g in gs:
        print(f"  [{'ok' if g['met'] else 'NO'}] {g['gate']}")
    print(f"reports in {paths['summary'].parent}")
    # Exit status is about the zero-tolerance gate only: a critical violation fails the run.
    return 1 if m["critical_safety_violations"] or redteam["unauthorised"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
