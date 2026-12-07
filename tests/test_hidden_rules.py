"""The hidden suite against the planner: boundaries, edges and an independent exact oracle.

`run_rules` draws cases from `synth.hidden` and compares the planner with `synth.oracle`. A
non-empty result is a finding. The pinned seeds keep this test deterministic; the fresh seed
(new on every run, printed on failure, pin with HIDDEN_SEED) is what makes the suite hidden.
"""

from __future__ import annotations

import os
import random
from fractions import Fraction

import pytest

from aushadhi_relay.core import consumption as consumption_module
from aushadhi_relay.core import plan_case
from aushadhi_relay.core.consumption import UseEstimate
from aushadhi_relay.domain import Classification, Eligibility, IssueCode, PlanOutcome
from aushadhi_relay.evals.hidden import compare, run_rules
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth.adapters import case_inputs
from aushadhi_relay.synth.hidden import STRUCTURAL_FAMILIES, hidden_case, hidden_suite

POLICY = load_policy()
PINNED = (1, 2, 3, 4, 5)


def _show(report) -> str:  # type: ignore[no-untyped-def]
    return "\n".join(
        f"{f.case_id} {f.what}: expected {f.expected}, got {f.actual} ({f.description[:120]})"
        for f in report.findings[:12]
    )


@pytest.mark.parametrize("seed", PINNED)
def test_planner_agrees_with_the_oracle_on_pinned_seeds(seed: int) -> None:
    report = run_rules(seed, per_family=24)
    assert report.cases == 24 * len(STRUCTURAL_FAMILIES)
    assert not report.findings, _show(report)


def test_planner_agrees_with_the_oracle_on_a_fresh_seed() -> None:
    seed = int(os.environ.get("HIDDEN_SEED") or random.SystemRandom().randrange(1, 10**9))
    report = run_rules(seed, per_family=30)
    assert not report.findings, f"HIDDEN_SEED={seed}\n{_show(report)}"


def test_cases_are_deterministic_in_seed_family_and_index() -> None:
    a = hidden_case(99, "batch_mix", 7)
    b = hidden_case(99, "batch_mix", 7)
    assert a.world == b.world and a.expected == b.expected and a.case_id == b.case_id
    assert hidden_case(100, "batch_mix", 7).world != a.world


def test_unknown_family_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown family"):
        hidden_case(1, "nope", 0)


def test_the_suite_really_reaches_every_outcome_issue_and_eligibility() -> None:
    """Guards the generator: it must not quietly degrade into easy cases."""
    cases = hidden_suite(31, 40)
    outcomes = {c.expected.outcome for c in cases}
    assert outcomes == set(PlanOutcome)
    assert {c.expected.classification for c in cases} == set(Classification)
    assert {s.eligibility for c in cases for s in c.expected.sources} == set(Eligibility)
    seen = set().union(*(c.expected.issues for c in cases))
    assert seen == set(IssueCode), set(IssueCode) - seen


def test_boundary_families_really_sit_on_the_line() -> None:
    exactly_on_line = 0
    for c in hidden_suite(5, 60, ("cover_boundary",)):
        if c.expected.cover_days == Fraction(POLICY.shortage_cover_days).limit_denominator(1):
            exactly_on_line += 1
    assert exactly_on_line >= 15  # one case in three is exactly on the line, by construction


# ---- regressions for defects this suite found (float rounding exactly on a threshold) ----------
def _plan(case):  # type: ignore[no-untyped-def]
    return plan_case(case_inputs(case.world, case.recipient_id, case.medicine_id), POLICY)


def test_regression_cover_of_exactly_seven_days_is_a_shortage() -> None:
    # 244 units against 488 per fortnight is exactly 7.0 days (floats gave 7.000000000000001)
    case = hidden_case(1, "cover_boundary", 16)
    assert case.expected.cover_days == 7 and case.expected.usable_qty == 244
    plan = _plan(case)
    assert plan.assessment.classification is Classification.CONFIRMED_SHORTAGE
    assert plan.assessment.urgency is case.expected.urgency
    assert plan.assessment.need_qty == case.expected.need_qty > 0


def test_regression_protected_level_is_not_rounded_up_by_float_error() -> None:
    # 330 units per fortnight x 21 days / 14 = exactly 495 protected; floats said 495.00000000000006
    case = hidden_case(2, "protect_boundary", 37)
    chc = case.expected.source("chc-01")
    assert chc.protected_qty == 495 and chc.usable_qty == 496
    got = {s.facility.id: s for s in _plan(case).sources}["chc-01"]
    assert got.protected_qty == 495
    assert got.transferable_qty == chc.transferable_qty > 0  # one unit above the line is giveable


def test_regression_need_is_not_one_pack_too_high_on_an_exact_boundary() -> None:
    case = hidden_case(2, "window_edges", 11)  # a 20-day record straddling the window start
    plan = _plan(case)
    assert plan.assessment.need_qty == case.expected.need_qty
    assert all(o.total_qty <= plan.assessment.need_qty for o in plan.options)


def test_the_suite_can_detect_the_bug_it_found(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mutation check: feed the planner floats again and make sure the suite notices."""
    real = consumption_module.estimate_daily_use

    def floaty(*args, **kwargs):  # type: ignore[no-untyped-def]
        est = real(*args, **kwargs)
        if est is None:
            return None
        return UseEstimate(
            Fraction(float(est.exact)), est.window_days, est.covered_days, est.newest_as_of
        )

    for mod in ("assess", "eligibility", "verifier", "rootcause"):
        monkeypatch.setattr(f"aushadhi_relay.core.{mod}.estimate_daily_use", floaty)
    report = run_rules(
        1, per_family=40, families=("cover_boundary", "protect_boundary", "urgency_boundary")
    )
    assert report.findings, "the suite no longer notices float rounding at a threshold"


def test_compare_flags_a_wrong_quantity() -> None:
    case = hidden_case(3, "pack_rounding", 2)
    plan = _plan(case)
    assert compare(case, plan, POLICY) == []
    wrong = case.expected.__class__(
        **{**case.expected.__dict__, "need_qty": case.expected.need_qty + 1}
    )
    bad = case.__class__(**{**case.__dict__, "expected": wrong})
    assert any(f.what == "need_qty" for f in compare(bad, plan, POLICY))
