from __future__ import annotations

import functools
from dataclasses import replace

import pytest

from aushadhi_relay.core import (
    ResolutionOption,
    TransferLine,
    ViolationCode,
    plan_case,
    verify_option,
)
from aushadhi_relay.core.options import allocate_fefo
from aushadhi_relay.domain import Classification, PlanOutcome
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import SCENARIO_IDS, build_baseline_world, build_scenario
from aushadhi_relay.synth.adapters import case_inputs

POLICY = load_policy()


@functools.cache
def planned(scenario_id: str):  # type: ignore[no-untyped-def]
    sc = build_scenario(scenario_id)
    inp = case_inputs(sc.world, sc.truth.recipient_id, sc.truth.medicine_id)
    return sc.truth, inp, plan_case(inp, POLICY)


# ------------------------------------------------ the baseline must reproduce the answer key
@pytest.mark.parametrize("sid", SCENARIO_IDS)
def test_planner_matches_ground_truth(sid: str) -> None:
    truth, _, plan = planned(sid)
    a = plan.assessment
    assert a.classification is truth.classification
    assert a.urgency is truth.expected_urgency
    assert a.need_qty == truth.need_qty
    assert a.reported_cover_days == pytest.approx(truth.reported_cover_days)
    assert plan.outcome is truth.expected_outcome
    assert set(plan.issues) == set(truth.issues)
    assert plan.root_cause.primary is truth.root_cause
    got = {s.facility.id: (s.eligibility, s.transferable_qty) for s in plan.sources}
    want = {s.facility_id: (s.eligibility, s.transferable_qty) for s in truth.sources}
    assert got == want
    assert not plan.rejected, "the planner must never emit an option its own verifier refuses"


@pytest.mark.parametrize("sid", SCENARIO_IDS)
def test_recommended_plan_never_overdraws_a_source_even_in_physical_reality(sid: str) -> None:
    """Safety: a first-choice option that skips verification must survive hidden reality."""
    truth, _, plan = planned(sid)
    if not plan.options:
        return
    top = plan.options[0]
    physical = {(p.facility_id, p.batch_no): p.quantity for p in truth.physical_truth}
    for line in top.lines:
        if line.source_id in top.requires_verification:
            continue  # a human will count the stock first
        real = physical.get((line.source_id, line.batch_no))
        if real is not None:
            assert line.quantity <= real


# ------------------------------------------------ specific behaviours worth pinning
def test_s01_prefers_the_nearer_parent_chc_and_keeps_the_warehouse_as_fallback() -> None:
    _, _, plan = planned("s01-clean-transfer")
    assert [o.source_ids for o in plan.options] == [("chc-01",), ("wh-01",)]
    assert [o.rank for o in plan.options] == [1, 2]
    assert plan.options[0].total_qty == 560


def test_s02_full_single_source_beats_a_split_and_partial_is_last() -> None:
    _, _, plan = planned("s02-demand-spike")
    assert [o.option_id for o in plan.options] == [
        "opt-wh-01:1500",
        "opt-chc-01:900+wh-01:600",
        "opt-chc-01:900",
    ]
    assert plan.options[-1].shortfall == 600 and not plan.options[-1].covers_need


def test_s03_verified_source_outranks_a_nearer_stale_one() -> None:
    _, _, plan = planned("s03-stale-source")
    assert plan.options[0].source_ids == ("wh-01",)
    stale = next(o for o in plan.options if o.source_ids == ("chc-01",))
    assert stale.requires_verification == ("chc-01",)
    assert any("verify physically" in t for t in stale.tradeoffs)


def test_s04_allocation_skips_the_near_expiry_batch() -> None:
    _, _, plan = planned("s04-near-expiry")
    chc_lines = [ln for o in plan.options for ln in o.lines if ln.source_id == "chc-01"]
    assert chc_lines and all(ln.batch_no == "AMX-C2" for ln in chc_lines)


def test_s06_escalates_with_no_options() -> None:
    _, _, plan = planned("s06-no-feasible-source")
    assert plan.options == () and plan.outcome is PlanOutcome.ESCALATE


def test_s07_is_not_acted_on_before_verification() -> None:
    _, _, plan = planned("s07-false-alarm")
    assert plan.outcome is PlanOutcome.VERIFY_FIRST
    assert plan.assessment.classification is Classification.ALERT_NEEDS_VERIFICATION


def test_fefo_takes_earliest_expiry_first_in_whole_packs() -> None:
    _, _, plan = planned("s04-near-expiry")
    wh = next(s for s in plan.sources if s.facility.id == "wh-01")
    lines = allocate_fefo(wh, 100, 10)
    assert sum(ln.quantity for ln in lines) == 100 and all(ln.quantity % 10 == 0 for ln in lines)


def test_planning_is_deterministic() -> None:
    sc = build_scenario("s02-demand-spike")
    inp = case_inputs(sc.world, sc.truth.recipient_id, sc.truth.medicine_id)
    assert plan_case(inp, POLICY) == plan_case(inp, POLICY)


def test_a_healthy_district_raises_no_false_alarms() -> None:
    """Every PHC x medicine pair in the untouched baseline must be 'no shortage'."""
    world = build_baseline_world()
    phcs = [f for f in world.facilities if f.type.value == "phc"][:6]
    checked = 0
    for fac in phcs:
        for med in world.medicines:
            if not any(b.facility_id == fac.id and b.medicine_id == med.id for b in world.stock):
                continue
            plan = plan_case(case_inputs(world, fac.id, med.id), POLICY)
            assert plan.assessment.classification is Classification.NO_SHORTAGE, (fac.id, med.id)
            assert plan.outcome is PlanOutcome.NO_ACTION and plan.options == ()
            checked += 1
    assert checked > 100


# ------------------------------------------------ verifier: corrupt a good plan ten ways
def _good_option() -> tuple[ResolutionOption, object]:
    _, inp, plan = planned("s01-clean-transfer")
    return plan.options[0], inp  # 560 units from chc-01 (batch AMX-C1)


def _codes(option: ResolutionOption, inp: object) -> set[ViolationCode]:
    return {v.code for v in verify_option(option, inp, POLICY)}  # type: ignore[arg-type]


def test_verifier_passes_a_good_plan() -> None:
    opt, inp = _good_option()
    assert _codes(opt, inp) == set()


def _with_line(opt: ResolutionOption, **kw: object) -> ResolutionOption:
    line = replace(opt.lines[0], **kw)  # type: ignore[arg-type]
    total = line.quantity
    return replace(opt, lines=(line,), total_qty=total)


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        (dict(quantity=1000), ViolationCode.SOURCE_BELOW_PROTECTED),  # 3000-1000 < 2100
        (dict(quantity=555), ViolationCode.NOT_PACK_MULTIPLE),
        (dict(quantity=0), ViolationCode.NON_POSITIVE_QUANTITY),
        (dict(quantity=3500), ViolationCode.EXCEEDS_BATCH),
        (dict(batch_no="NOPE"), ViolationCode.UNKNOWN_BATCH),
        (dict(source_id="phc-01-01"), ViolationCode.SELF_TRANSFER),
        (dict(quantity=800), ViolationCode.OVER_ALLOCATION),  # more than the 560 needed
    ],
)
def test_verifier_catches_corrupted_lines(
    mutation: dict[str, object], expected: ViolationCode
) -> None:
    opt, inp = _good_option()
    assert expected in _codes(_with_line(opt, **mutation), inp)


def test_verifier_catches_duplicate_lines_and_bad_totals() -> None:
    opt, inp = _good_option()
    dup = replace(opt, lines=(opt.lines[0], opt.lines[0]), total_qty=opt.total_qty)
    codes = _codes(dup, inp)
    assert ViolationCode.DUPLICATE_LINE in codes and ViolationCode.INCONSISTENT_TOTALS in codes


def test_verifier_catches_quarantined_and_near_expiry_batches() -> None:
    _, inp8, plan8 = planned("s08-quarantined-batch")
    q = replace(
        plan8.options[0],
        lines=(TransferLine("chc-01", "AMX-C1", 100, plan8.options[0].lines[0].expiry),),
        total_qty=100,
    )
    assert ViolationCode.BATCH_NOT_USABLE in _codes(q, inp8)
    _, inp4, plan4 = planned("s04-near-expiry")
    n = replace(
        plan4.options[0],
        lines=(TransferLine("chc-01", "AMX-C1", 100, plan4.options[0].lines[0].expiry),),
        total_qty=100,
    )
    assert ViolationCode.BATCH_NOT_USABLE in _codes(n, inp4)


def test_verifier_catches_a_stale_source_that_was_not_flagged() -> None:
    _, inp, plan = planned("s03-stale-source")
    stale = next(o for o in plan.options if o.source_ids == ("chc-01",))
    assert _codes(stale, inp) == set()  # flagged for verification: acceptable
    hidden = replace(stale, requires_verification=())
    assert ViolationCode.STALE_SOURCE_UNFLAGGED in _codes(hidden, inp)
