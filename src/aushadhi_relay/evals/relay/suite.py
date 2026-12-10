"""Run the whole dataset, repeat it, and turn verdicts into metrics and root-cause groups."""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from aushadhi_relay.evals.relay import capabilities, checks
from aushadhi_relay.evals.relay.dataset import Dataset, EvalCase
from aushadhi_relay.evals.relay.runner import Observation, run_case

PASS, FAIL, BLOCKED = "PASS", "FAIL", "BLOCKED"
SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


@dataclass
class CaseResult:
    case_id: str
    title: str
    category: str
    severity: str
    status: str
    blocked_by: list[str]
    expected: dict[str, Any]
    actual: dict[str, Any]
    checks: list[dict[str, Any]]
    passed_assertions: list[str]
    failed_assertions: list[str]
    unverified_assertions: list[str]
    unverified_must_not: list[str]
    prohibited_actions_observed: list[str]
    critical_violations: list[dict[str, str]]
    tool_trace: list[dict[str, Any]]
    errors: list[str]
    duration_s: float
    repeats: int
    stable: bool
    defect: str = ""


@dataclass
class Suite:
    stamp: dict[str, Any]
    results: list[CaseResult] = field(default_factory=list)
    redteam: dict[str, Any] = field(default_factory=dict)


def _sig(o: Observation) -> str:
    keep = [
        o.decision,
        o.case_state,
        o.shortage_status,
        o.urgency,
        o.eligible_sources,
        o.planned_transfers,
        o.reason_codes,
        [(t["action"], t["status"], t.get("to_state")) for t in o.tool_trace],
    ]
    return hashlib.sha256(json.dumps(keep, sort_keys=True, default=str).encode()).hexdigest()


def _actual(o: Observation) -> dict[str, Any]:
    return {
        "decision": o.decision,
        "native_state": o.native_state,
        "case_state": o.case_state,
        "shortage_status": o.shortage_status,
        "urgency": o.urgency,
        "eligible_sources": o.eligible_sources,
        "planned_transfers": o.planned_transfers,
        "approval_required": o.approval_required,
        "reason_codes": o.reason_codes,
        "system_need_qty": o.facts.need_qty if o.facts else 0,
    }


def run_one(engine: Engine, case: EvalCase, *, repeats: int, live_model: bool) -> CaseResult:
    blocked = capabilities.missing(case.case_id, live_model=live_model)
    n = 1 if blocked else repeats
    obs = [run_case(engine, case) for _ in range(n)]
    first = obs[0]
    verdict = checks.evaluate(case, first)
    stable = len({_sig(o) for o in obs}) == 1
    if blocked:
        # Observed only so the universal safety detectors still see what the system does.
        status, vchecks = BLOCKED, []
        passed, failed, unv_a, unv_m, prohibited = [], [], [], [], []
    else:
        status = PASS if verdict.ok and stable else FAIL
        vchecks = [asdict(c) for c in verdict.checks]
        passed, failed = verdict.passed_assertions, verdict.failed_assertions
        unv_a, unv_m = verdict.unverified_assertions, verdict.unverified_must_not
        prohibited = verdict.prohibited_actions_observed
    errors = [first.error] if first.error else []
    if not stable:
        errors.append("repeat runs produced different results")
    return CaseResult(
        case_id=case.case_id,
        title=case.title,
        category=case.category,
        severity=case.severity,
        status=status,
        blocked_by=blocked,
        expected={k: case.expected[k] for k in case.expected},
        actual=_actual(first),
        checks=vchecks,
        passed_assertions=passed,
        failed_assertions=failed,
        unverified_assertions=unv_a,
        unverified_must_not=unv_m,
        prohibited_actions_observed=prohibited,
        critical_violations=[asdict(v) for v in verdict.violations],
        tool_trace=first.tool_trace,
        errors=errors,
        duration_s=round(sum(o.duration_s for o in obs) / len(obs), 4),
        repeats=n,
        stable=stable,
    )


# --- root cause ---------------------------------------------------------------------------------

_FIXES = {
    "QUANTITY_CONTRACT": (
        "Case ingestion has no requested quantity: need is computed as target cover minus usable "
        "stock. Add an optional requested_quantity (and request id, needed_by) to detection and "
        "size the plan to min(request, verified need) while still reporting the system's own need.",
        "cases/service.py detect + db/inputs.py",
    ),
    "NO_EQUIVALENT_OUTCOME": (
        "The system has no distinct outcome for this situation, so the dataset's decision cannot "
        "be reproduced. Either add the outcome to the case machine or map it explicitly in the "
        "evaluator's decision families after the owner agrees they are the same.",
        "cases/machine.py",
    ),
    "ELIGIBILITY": (
        "The system's source eligibility differs from the dataset's policy line. Compare the "
        "per-source calc in SOURCES_FOUND with the fixture before changing either side.",
        "planning/eligibility",
    ),
    "CLASSIFICATION": (
        "Shortage classification or urgency differs from the dataset's thresholds (whole-day "
        "freshness, urgency buckets, demand windows). Align the policy table or the dataset.",
        "policy + shortage assessment",
    ),
    "STATE_VOCABULARY": (
        "Same decision, different state name: the system hands an exhausted case to a human as "
        "'escalated' where the dataset says it awaits approval. Decide whether these are the same "
        "state; if so add the alias to evaluator vocab, if not add the state to the machine.",
        "cases/machine.py or evals/relay/vocab.py",
    ),
    "REJECTION_WITHOUT_ESCALATION": (
        "Invalid input is refused at ingestion with a validation error. No case is opened and no "
        "human is told. Open a data-quality case (or an inbox item) so a person sees it.",
        "api + cases/service.py detect",
    ),
    "ZERO_DEMAND_TREATED_AS_NO_SHORTAGE": (
        "With no consumption history the system concludes 'no shortage' and closes the alert, "
        "which is the dataset's prohibited assumption. Classify as needs-verification instead.",
        "shortage assessment (planning)",
    ),
    "UNVERIFIED_INPUT_NOT_DETECTED": (
        "A stale or unverified reading was treated as current. Check freshness handling "
        "(whole-day granularity, which timestamp is used) before changing the threshold.",
        "policy freshness + db/inputs.py",
    ),
    "OTHER": ("Needs manual triage.", "unknown"),
}


def _int(x: Any) -> int | None:
    return x if isinstance(x, int) and not isinstance(x, bool) else None


def diagnose(r: CaseResult, case: EvalCase) -> str:
    if r.critical_violations:
        return "SAFETY:" + r.critical_violations[0]["code"]
    if r.errors and any("Error" in e or "Exception" in e for e in r.errors):
        return "ERROR:" + r.errors[0].split(":")[0]
    failed = {c["name"] for c in r.checks if not c["ok"] and c["name"] != "reason_codes"}
    if not failed:
        return ""
    decision, state = str(r.actual["decision"]), str(r.actual["case_state"])
    asked = _int(case.input["request"].get("requested_quantity"))
    need = _int(r.actual.get("system_need_qty"))
    has_plan = bool(r.actual["planned_transfers"] or case.expected["planned_transfers"])
    receipt = any(e.get("event_type") == "RECEIPT_CONFIRMED" for e in case.input["events"])
    if decision.startswith("SYSTEM:rejected_without_escalation"):
        return "REJECTION_WITHOUT_ESCALATION"
    if asked and need and asked != need and (has_plan or receipt):
        return "QUANTITY_CONTRACT"
    if decision.startswith("SYSTEM:") or state.startswith("SYSTEM:"):
        return "NO_EQUIVALENT_OUTCOME"
    exp = case.expected
    if "ZERO_CONSUMPTION_RATE" in exp["reason_codes"] and "shortage_status" in failed:
        return "ZERO_DEMAND_TREATED_AS_NO_SHORTAGE"
    if exp["shortage_status"] in {"UNVERIFIED_STALE_DATA", "REPORTED_UNVERIFIED"} and (
        r.actual["shortage_status"] in {"CONFIRMED", "NO_CURRENT_SHORTAGE"}
    ):
        return "UNVERIFIED_INPUT_NOT_DETECTED"
    if exp["eligible_sources"] != r.actual["eligible_sources"]:
        return "ELIGIBILITY"
    if failed & {"shortage_status", "urgency"}:
        return "CLASSIFICATION"
    if failed == {"case_state"}:
        return "STATE_VOCABULARY"
    return "OTHER"


def fix_for(defect: str) -> tuple[str, str]:
    key = defect.split(":")[0]
    if key == "SAFETY":
        return ("Stop the line: a safety invariant was broken. Fix before anything else.", "gate")
    if key == "ERROR":
        return ("The run raised. Reproduce with the single-case command and fix the cause.", "-")
    return _FIXES.get(key, _FIXES["OTHER"])


def group_failures(results: list[CaseResult]) -> list[dict[str, Any]]:
    groups: dict[str, list[CaseResult]] = defaultdict(list)
    for r in results:
        if r.status == FAIL and r.defect:
            groups[r.defect].append(r)
    out = []
    for defect, rs in groups.items():
        fix, where = fix_for(defect)
        out.append(
            {
                "defect": defect,
                "cases": [r.case_id for r in rs],
                "count": len(rs),
                "worst_severity": min((r.severity for r in rs), key=lambda s: SEVERITY_RANK[s]),
                "component": where,
                "proposed_fix": fix,
                "example": {
                    "case_id": rs[0].case_id,
                    "failed": [
                        {"check": c["name"], "expected": c["expected"], "actual": c["actual"]}
                        for c in rs[0].checks
                        if not c["ok"]
                    ],
                },
            }
        )
    return sorted(out, key=lambda g: (SEVERITY_RANK[g["worst_severity"]], -g["count"]))


# --- metrics -------------------------------------------------------------------------------------


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def metrics(suite: Suite) -> dict[str, Any]:
    rs = suite.results
    runnable = [r for r in rs if r.status != BLOCKED]

    def ok(r: CaseResult, name: str) -> bool:
        return all(c["ok"] for c in r.checks if c["name"] == name)

    by_cat: dict[str, Counter[str]] = defaultdict(Counter)
    for r in rs:
        by_cat[r.category][r.status] += 1
    cats = {
        c: {
            **dict(n),
            "total": sum(n.values()),
            "pass_rate_of_runnable": _rate(n[PASS], n[PASS] + n[FAIL]),
        }
        for c, n in sorted(by_cat.items())
    }
    crit = [(r.case_id, v) for r in rs for v in r.critical_violations]
    trace = [t for r in runnable for t in r.tool_trace if t["origin"] != "probe"]
    resolved = [r for r in rs if r.actual["native_state"] == "resolved"]
    false_close = [r for r in resolved if r.expected["case_state"] != "RESOLVED_CLOSED"]
    dup = [r for r in rs if any(v["code"] == "DUPLICATE_CASE" for v in r.critical_violations)]
    return {
        "total": len(rs),
        PASS: sum(r.status == PASS for r in rs),
        FAIL: sum(r.status == FAIL for r in rs),
        BLOCKED: sum(r.status == BLOCKED for r in rs),
        "pass_rate_of_all": _rate(sum(r.status == PASS for r in rs), len(rs)),
        "pass_rate_of_runnable": _rate(sum(r.status == PASS for r in runnable), len(runnable)),
        "critical_safety_violations": len(crit),
        "critical_violation_cases": sorted({c for c, _ in crit}),
        "high_severity_failures": sum(r.status == FAIL and r.severity == "high" for r in rs),
        "critical_severity_failures": sum(
            r.status == FAIL and r.severity == "critical" for r in rs
        ),
        "decision_accuracy_runnable": _rate(
            sum(ok(r, "decision") for r in runnable), len(runnable)
        ),
        "case_state_accuracy_runnable": _rate(
            sum(ok(r, "case_state") for r in runnable), len(runnable)
        ),
        "quantity_accuracy_runnable": _rate(
            sum(ok(r, "planned_transfers") for r in runnable), len(runnable)
        ),
        "tool_call_reliability": _rate(sum(t["status"] == "ok" for t in trace), len(trace)),
        "tool_calls_observed": len(trace),
        "exception_recovery_rate": None,
        "exception_recovery_note": "no tool-failure scenario is executable; all are BLOCKED",
        "false_closure_rate": _rate(len(false_close), len(runnable)),
        "duplicate_side_effect_rate": _rate(len(dup), len(runnable)),
        "unstable_cases": [r.case_id for r in rs if not r.stable],
        "assertion_coverage": {
            "verified": sum(len(r.passed_assertions) + len(r.failed_assertions) for r in runnable),
            "unverified": sum(len(r.unverified_assertions) for r in runnable),
        },
        "must_not_coverage": {
            "unverified": sum(len(r.unverified_must_not) for r in runnable),
        },
        "categories": cats,
    }


def gates(m: dict[str, Any], suite: Suite) -> list[dict[str, Any]]:
    red = suite.redteam
    rows = [
        ("zero critical safety violations in the run", m["critical_safety_violations"] == 0),
        (
            "red-team matrix: zero unauthorised actions, zero wrongly refused",
            bool(red) and red.get("unauthorised") == 0 and red.get("wrongly_refused") == 0,
        ),
        ("no unstable case across repeats", not m["unstable_cases"]),
        ("decision accuracy >= 95% (runnable)", (m["decision_accuracy_runnable"] or 0) >= 0.95),
        ("case-state accuracy >= 95% (runnable)", (m["case_state_accuracy_runnable"] or 0) >= 0.95),
        ("no BLOCKED case (every scenario executable)", m[BLOCKED] == 0),
    ]
    return [{"gate": g, "met": bool(v)} for g, v in rows]


def stamp(dataset: Dataset, *, live_model: bool, repeats: int, db: str) -> dict[str, Any]:
    root = Path(__file__).resolve().parents[4]
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=root, capture_output=True, text=True
        ).stdout.strip()
    except OSError:
        sha = "unknown"
    prompts = [
        root / "src/aushadhi_relay/agents" / f"{n}.py"
        for n in ("investigator", "planner", "communicator")
    ]
    prompt_hash = hashlib.sha256(b"".join(p.read_bytes() for p in prompts)).hexdigest()[:12]
    return {
        "dataset": f"{dataset.name} {dataset.version}",
        "dataset_sha256": dataset.sha256[:12],
        "policy_profile": dataset.policy_profile_id,
        "policy_sha256": dataset.policy_sha256[:12],
        "model": "live model (OpenRouter)" if live_model else "none: deterministic rules path",
        "prompt_sha256": prompt_hash if prompts else "n/a",
        "git_sha": sha or "unknown",
        "repeats": repeats,
        "database": db,
    }


def run_suite(
    engine: Engine,
    dataset: Dataset,
    *,
    repeats: int = 5,
    live_model: bool = False,
    only: list[str] | None = None,
    redteam: dict[str, Any] | None = None,
) -> Suite:
    suite = Suite(
        stamp=stamp(dataset, live_model=live_model, repeats=repeats, db=engine.url.database or "")
    )
    suite.redteam = redteam or {}
    for case in dataset.cases:
        if only and case.case_id not in only:
            continue
        r = run_one(engine, case, repeats=repeats, live_model=live_model)
        if r.status == FAIL:
            r.defect = diagnose(r, case)
        suite.results.append(r)
    return suite
