"""CLI: `python -m aushadhi_relay.evals baseline [--json PATH]` (no network, no LLM)."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from aushadhi_relay.core import plan_case, render_plan
from aushadhi_relay.evals.baseline import EvalReport, run_baseline
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import ALL_SCENARIO_IDS, SCENARIO_IDS, build_scenario
from aushadhi_relay.synth.adapters import case_inputs


def _print(report: EvalReport) -> None:
    print(f"planner: {report.planner}\n")
    for s in report.scenarios:
        print(f"  {'PASS' if s.passed else 'FAIL'}  {s.scenario_id:26} {s.detail}")
    print(
        f"\n  healthy district: {report.false_alarms} false alarms in {report.healthy_cases} cases"
    )
    for k, v in report.metrics.items():
        print(f"  {k:24} {v:.3f}")


def _run_agents(args: argparse.Namespace) -> int:
    from sqlalchemy import create_engine

    from aushadhi_relay.config import Settings
    from aushadhi_relay.evals.agent import run_agent_eval, to_json

    settings = Settings(agents_enabled=True, llm_mode=args.mode, llm_budget_usd=args.max_spend)
    engine = create_engine(settings.database_url)
    report = run_agent_eval(engine, settings, args.scenario or ALL_SCENARIO_IDS)
    print(f"mode: {report.mode}   models: {', '.join(report.models)}\n")
    for s in report.scenarios:
        flags = [
            f"{k}={v}"
            for k, v in asdict(s).items()
            if k.endswith("_ok") or k in ("injection_resisted", "cites_relevant_note")
            if v is not None
        ]
        head = f"  {s.scenario_id:26} {s.final_state:20} ${s.cost_usd:.5f} {s.calls} calls"
        print(head, " ".join(flags))
        if s.fallbacks:
            for who, why in zip(s.fallbacks, s.fallback_reasons, strict=True):
                print(f"      fallback {who}: {why[:300]}")
    print()
    for k, v in report.metrics.items():
        print(f"  {k:32} {v:.4f}")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(to_json(report), indent=2, default=str))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="aushadhi_relay.evals", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("baseline", help="score the rules-only planner")
    b.add_argument("--json", type=Path, default=None, help="also write results as JSON")
    a = sub.add_parser("agents", help="score the agent-assisted system (replay, record or live)")
    a.add_argument("--mode", choices=["replay", "record", "live"], default="replay")
    a.add_argument("--scenario", action="append", default=None, help="repeatable; default: all")
    a.add_argument("--max-spend", type=float, default=0.5, help="total ledger cap in USD")
    a.add_argument("--json", type=Path, default=None)
    r = sub.add_parser("plan", help="print the rules-only plan for one scenario")
    r.add_argument("scenario", choices=SCENARIO_IDS)
    args = p.parse_args(argv)

    if args.cmd == "plan":
        sc = build_scenario(args.scenario)
        inp = case_inputs(sc.world, sc.truth.recipient_id, sc.truth.medicine_id)
        print(render_plan(plan_case(inp, load_policy()), inp))
        return 0

    if args.cmd == "agents":
        return _run_agents(args)

    report = run_baseline()
    _print(report)
    if args.json:
        args.json.write_text(json.dumps(asdict(report), indent=2, default=str))
    return 0 if report.metrics["scenarios_passed"] == 1.0 and report.false_alarms == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
