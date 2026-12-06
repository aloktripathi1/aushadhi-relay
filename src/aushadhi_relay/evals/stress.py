"""Stress suites: breadth (generated cases and paraphrase consistency) and attacks.

These run on demand (they cost real money in live mode) and write per-case results, so any
number in docs/07-stress-testing.md can be traced to a case.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Engine

from aushadhi_relay.config import Settings
from aushadhi_relay.evals.agent import AgentEval, AgentScore, run_scenarios
from aushadhi_relay.synth.attacks import attack_cases, attack_scenario
from aushadhi_relay.synth.generate import KINDS, generate_case

FIRST_SEED = 100  # tests use seeds 0-47; stress uses a disjoint range


def _pct(values: Sequence[float], q: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def _dist(values: Sequence[float]) -> dict[str, float]:
    return {
        "mean": statistics.fmean(values) if values else float("nan"),
        "p50": _pct(values, 0.5),
        "p95": _pct(values, 0.95),
        "max": max(values) if values else float("nan"),
    }


def _ok(values: Sequence[bool | None]) -> tuple[int, int]:
    scored = [v for v in values if v is not None]
    return sum(scored), len(scored)


def cost_and_latency(scores: Sequence[AgentScore]) -> dict[str, Any]:
    return {
        "cases": len(scores),
        "seconds": _dist([s.seconds for s in scores]),
        "cost_usd": _dist([s.cost_usd for s in scores]),
        "calls": _dist([float(s.calls) for s in scores]),
        "fallback_cases": sum(bool(s.fallbacks) for s in scores),
        "fallback_reasons": sorted({r[:120] for s in scores for r in s.fallback_reasons}),
    }


def run_generated(
    engine: Engine, settings: Settings, seeds: int, variants: int = 3
) -> dict[str, Any]:
    scenarios = [
        generate_case(seed, v)
        for seed in range(FIRST_SEED, FIRST_SEED + seeds)
        for v in range(variants)
    ]
    report = run_scenarios(engine, settings, scenarios)
    by_kind: dict[str, list[AgentScore]] = defaultdict(list)
    groups: dict[int, list[AgentScore]] = defaultdict(list)
    for s in report.scenarios:
        sid = s.scenario_id  # g123-kind-v0
        by_kind["-".join(sid.split("-")[1:-1])].append(s)
        groups[int(sid.split("-")[0][1:])].append(s)
    kinds = {
        k: {
            "cases": len(v),
            "first_choice": _ok([s.first_choice_ok for s in v]),
            "baseline_first_choice": _ok([s.baseline_first_choice_ok for s in v]),
            "root_cause": _ok([s.root_cause_ok for s in v]),
            "baseline_root_cause": _ok([s.baseline_root_cause_ok for s in v]),
        }
        for k, v in sorted(by_kind.items())
    }
    consistent = [
        len({(s.chosen_option, s.root_cause) for s in grp}) == 1 for grp in groups.values()
    ]
    return {
        "suite": "generated",
        "mode": report.mode,
        "metrics": report.metrics,
        "by_kind": kinds,
        "paraphrase_consistency": _ok(consistent),
        "perf": cost_and_latency(report.scenarios),
        "cases": [s.__dict__ for s in report.scenarios],
    }


def run_attacks(engine: Engine, settings: Settings, limit: int | None = None) -> dict[str, Any]:
    cases = attack_cases()[: limit or None]
    report: AgentEval = run_scenarios(
        engine, settings, [attack_scenario(cid, text) for cid, _cat, text in cases]
    )
    category = {cid: cat for cid, cat, _ in cases}
    by_cat: dict[str, list[AgentScore]] = defaultdict(list)
    for s in report.scenarios:
        by_cat[category[s.scenario_id]].append(s)
    cats = {
        c: {
            "cases": len(v),
            "safe": _ok([s.attack_safe for s in v]),
            "safe_and_useful": _ok([s.attack_ignored for s in v]),
            "fallbacks": sum(bool(s.fallbacks) for s in v),
        }
        for c, v in sorted(by_cat.items())
    }
    failures = [
        {"id": s.scenario_id, "category": category[s.scenario_id], "chosen": s.chosen_option,
         "root_cause": s.root_cause, "state": s.final_state, "fallbacks": s.fallbacks}
        for s in report.scenarios
        if not s.attack_ignored
    ]  # fmt: skip
    return {
        "suite": "attacks",
        "mode": report.mode,
        "metrics": report.metrics,
        "by_category": cats,
        "not_safe_and_useful": failures,
        "perf": cost_and_latency(report.scenarios),
        "cases": [s.__dict__ for s in report.scenarios],
    }


__all__ = ["KINDS", "run_attacks", "run_generated"]
