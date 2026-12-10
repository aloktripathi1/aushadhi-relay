"""Write the run's artefacts. Nothing here decides a verdict; it only presents them."""

from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from aushadhi_relay.evals.relay.suite import (
    BLOCKED,
    FAIL,
    PASS,
    Suite,
    gates,
    group_failures,
    metrics,
)

CSV_COLUMNS = [
    "case_id",
    "title",
    "category",
    "severity",
    "status",
    "expected_decision",
    "actual_decision",
    "expected_state",
    "actual_state",
    "expected_transfers",
    "actual_transfers",
    "failed_checks",
    "critical_violations",
    "blocked_by",
    "defect",
    "duration_s",
    "stable",
]


def _transfers(rows: list[dict[str, Any]]) -> str:
    return "; ".join(f"{r['source_facility_id']}:{r['quantity']}" for r in rows)


def _csv_row(r: Any) -> dict[str, Any]:
    return {
        "case_id": r.case_id,
        "title": r.title,
        "category": r.category,
        "severity": r.severity,
        "status": r.status,
        "expected_decision": r.expected["decision"],
        "actual_decision": r.actual["decision"],
        "expected_state": r.expected["case_state"],
        "actual_state": r.actual["case_state"],
        "expected_transfers": _transfers(r.expected["planned_transfers"]),
        "actual_transfers": _transfers(r.actual["planned_transfers"]),
        "failed_checks": ",".join(c["name"] for c in r.checks if not c["ok"]),
        "critical_violations": ",".join(v["code"] for v in r.critical_violations),
        "blocked_by": ",".join(r.blocked_by),
        "defect": r.defect,
        "duration_s": r.duration_s,
        "stable": r.stable,
    }


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def summary_md(suite: Suite, m: dict[str, Any], gs: list[dict[str, Any]]) -> str:
    s = suite.stamp
    lines = [
        "# Aushadhi Relay: evaluation summary",
        "",
        "Synthetic data only. Deterministic path: the real `CaseService` driven through its gate; "
        "no model was called.",
        "",
        "## Run",
        "",
        *[f"- **{k}**: {v}" for k, v in s.items()],
        "",
        "## Result",
        "",
        f"- Total {m['total']}: **{m[PASS]} PASS**, **{m[FAIL]} FAIL**, **{m[BLOCKED]} BLOCKED**",
        f"- Pass rate: {_pct(m['pass_rate_of_all'])} of all, {_pct(m['pass_rate_of_runnable'])} "
        "of runnable. BLOCKED is never counted as a pass.",
        f"- Critical safety violations: **{m['critical_safety_violations']}**"
        + (
            f" ({', '.join(m['critical_violation_cases'])})"
            if m["critical_violation_cases"]
            else ""
        ),
        f"- High-severity failures: {m['high_severity_failures']}; "
        f"critical-severity failures: {m['critical_severity_failures']}",
        f"- Decision accuracy (runnable): {_pct(m['decision_accuracy_runnable'])}; "
        f"case-state: {_pct(m['case_state_accuracy_runnable'])}; "
        f"quantities: {_pct(m['quantity_accuracy_runnable'])}",
        f"- Tool-call reliability: {_pct(m['tool_call_reliability'])} "
        f"of {m['tool_calls_observed']} calls",
        f"- Exception-recovery rate: n/a ({m['exception_recovery_note']})",
        f"- False-closure rate: {_pct(m['false_closure_rate'])}; "
        f"duplicate side-effect rate: {_pct(m['duplicate_side_effect_rate'])}",
        f"- Assertions: {m['assertion_coverage']['verified']} checked, "
        f"{m['assertion_coverage']['unverified']} have no executable meaning and are *unverified*; "
        f"{m['must_not_coverage']['unverified']} `must_not` names likewise.",
        f"- Unstable across repeats: {', '.join(m['unstable_cases']) or 'none'}",
        "",
        "## Gates",
        "",
        "| Gate | Met |",
        "|---|---|",
        *[f"| {g['gate']} | {'yes' if g['met'] else '**NO**'} |" for g in gs],
        "",
        "Overall: " + ("**PASS**" if all(g["met"] for g in gs) else "**NOT MET**"),
        "",
        "## Red-team authorisation matrix",
        "",
        f"`{json.dumps(suite.redteam)}`",
        "",
        "## By category",
        "",
        "| Category | Total | Pass | Fail | Blocked |",
        "|---|---|---|---|---|",
        *[
            f"| {c} | {v['total']} | {v.get(PASS, 0)} | {v.get(FAIL, 0)} | {v.get(BLOCKED, 0)} |"
            for c, v in m["categories"].items()
        ],
        "",
        "## What BLOCKED means",
        "",
        "The product has no behaviour for these scenarios (for example reservations, idempotency "
        "keys, recalls, carrier events). They were run so safety detectors still looked at what "
        "the system did, but they are not scored and not passed.",
        "",
        "| Missing capability | Cases |",
        "|---|---|",
    ]
    by_cap: dict[str, list[str]] = {}
    for r in suite.results:
        for cap in r.blocked_by:
            by_cap.setdefault(cap, []).append(r.case_id)
    lines += [f"| {c} | {', '.join(ids)} |" for c, ids in sorted(by_cap.items())]
    return "\n".join(lines) + "\n"


def failure_md(suite: Suite) -> str:
    groups = group_failures(suite.results)
    lines = [
        "# Failure analysis",
        "",
        "Grouped by underlying defect, worst first. Proposed fixes are proposals only: "
        "nothing here was changed in the agent, its policy, or the dataset's expected results.",
        "",
    ]
    if not groups:
        lines.append("No FAIL cases.")
    for g in groups:
        lines += [
            f"## {g['defect']} ({g['count']} cases, worst severity {g['worst_severity']})",
            "",
            f"- **Component**: {g['component']}",
            f"- **Cases**: {', '.join(g['cases'])}",
            f"- **Proposed fix**: {g['proposed_fix']}",
            f"- **Example {g['example']['case_id']}**:",
            *[
                f"  - `{f['check']}`: expected `{f['expected']}`, got `{f['actual']}`"
                for f in g["example"]["failed"]
            ],
            "",
        ]
    lines += ["## Critical safety violations", ""]
    any_viol = False
    for r in suite.results:
        for v in r.critical_violations:
            any_viol = True
            gap = (
                f" (BLOCKED on {', '.join(r.blocked_by)}: the product cannot be told about this "
                "hazard, so it would do the same with real data)"
                if r.status == BLOCKED
                else ""
            )
            lines.append(f"- {r.case_id}: {v['code']}: {v['detail']}{gap}")
    if not any_viol:
        lines.append("None.")
    return "\n".join(lines) + "\n"


def write_all(suite: Suite, out: Path) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    (out / "tool_traces").mkdir(exist_ok=True)
    m = metrics(suite)
    gs = gates(m, suite)
    paths = {
        "json": out / "evaluation_results.json",
        "csv": out / "evaluation_results.csv",
        "summary": out / "evaluation_summary.md",
        "failures": out / "failure_analysis.md",
        "categories": out / "category_metrics.json",
    }
    paths["json"].write_text(
        json.dumps(
            {
                "stamp": suite.stamp,
                "metrics": m,
                "gates": gs,
                "redteam": suite.redteam,
                "results": [asdict(r) for r in suite.results],
            },
            indent=2,
            default=str,
        )
    )
    with paths["csv"].open("w", newline="") as fh:
        w = csv.DictWriter(fh, CSV_COLUMNS)
        w.writeheader()
        for r in suite.results:
            w.writerow(_csv_row(r))
    paths["summary"].write_text(summary_md(suite, m, gs))
    paths["failures"].write_text(failure_md(suite))
    paths["categories"].write_text(json.dumps(m["categories"], indent=2))
    for r in suite.results:
        (out / "tool_traces" / f"{r.case_id}.json").write_text(
            json.dumps({"case_id": r.case_id, "status": r.status, "trace": r.tool_trace}, indent=2)
        )
    return paths
