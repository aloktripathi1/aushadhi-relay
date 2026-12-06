"""Every scenario's hand-written ground truth must match an independent oracle."""

from __future__ import annotations

import functools
import json
from datetime import timedelta

import pytest

from aushadhi_relay.domain import (
    Classification,
    Eligibility,
    IssueCode,
    OrderStatus,
    RootCause,
    Urgency,
)
from aushadhi_relay.synth import (
    ALL_SCENARIO_IDS,
    SCENARIO_IDS,
    ExpectedOutcome,
    GroundTruth,
    build_scenario,
)
from aushadhi_relay.synth.__main__ import main as cli_main
from synth_oracle import (
    avg_daily_use,
    need,
    reading_age_days,
    reported_cover_days,
    transferable,
    urgency,
)

PACK = 10  # amoxicillin 500 mg


def test_at_least_six_scenarios_with_unique_ids() -> None:
    assert len(SCENARIO_IDS) >= 6
    assert len(set(SCENARIO_IDS)) == len(SCENARIO_IDS)


_cached = functools.cache(build_scenario)  # worlds are immutable, so sharing is safe


@pytest.fixture(params=SCENARIO_IDS)
def sc(request: pytest.FixtureRequest):  # type: ignore[no-untyped-def]
    return _cached(request.param)


def test_truth_matches_oracle_recipient(sc) -> None:  # type: ignore[no-untyped-def]
    w, t = sc.world, sc.truth
    pol = t.policy
    cover = reported_cover_days(w, t.recipient_id, t.medicine_id, pol)
    assert cover == pytest.approx(t.reported_cover_days)
    assert urgency(cover, pol) == t.expected_urgency
    assert need(w, t.recipient_id, t.medicine_id, pol, PACK) == t.need_qty


def test_truth_matches_oracle_sources(sc) -> None:  # type: ignore[no-untyped-def]
    w, t = sc.world, sc.truth
    for s in t.sources:
        qty, issues, elig = transferable(w, s.facility_id, t.medicine_id, t.policy, PACK)
        assert qty == s.transferable_qty, s.facility_id
        assert elig == s.eligibility, s.facility_id
        assert issues == set(s.issues), s.facility_id
    eligible_total = sum(
        s.transferable_qty for s in t.sources if s.eligibility is Eligibility.ELIGIBLE
    )
    assert eligible_total == t.feasible_total


def test_candidate_sources_are_exactly_those_listed(sc) -> None:  # type: ignore[no-untyped-def]
    w, t = sc.world, sc.truth
    holders = {b.facility_id for b in w.stock if b.medicine_id == t.medicine_id} - {t.recipient_id}
    assert holders == {s.facility_id for s in t.sources}


def test_physical_truth_changes_the_story_as_described(sc) -> None:  # type: ignore[no-untyped-def]
    w, t = sc.world, sc.truth
    counts = {(p.facility_id, p.batch_no): p.quantity for p in t.physical_truth}
    real = w.__class__(  # the same world, with true counts and fresh readings
        **{
            **w.__dict__,
            "stock": tuple(
                b.model_copy(
                    update={
                        "quantity": counts.get((b.facility_id, b.batch_no), b.quantity),
                        "provenance": b.provenance.model_copy(update={"as_of": w.now}),
                    }
                )
                for b in w.stock
            ),
        }
    )
    true_cover = reported_cover_days(real, t.recipient_id, t.medicine_id, t.policy)
    if t.physically_genuine_shortage:
        assert true_cover <= t.policy.urgency_high_days
    else:
        assert true_cover > t.policy.urgency_medium_days  # not a shortage at all
    for s in t.sources:
        if s.true_transferable_qty is not None:
            qty, _, _ = transferable(real, s.facility_id, t.medicine_id, t.policy, PACK)
            assert qty == s.true_transferable_qty


def test_outcome_is_consistent_with_classification_and_sources(sc) -> None:  # type: ignore[no-untyped-def]
    t = sc.truth
    if t.classification is Classification.ALERT_NEEDS_VERIFICATION:
        assert t.expected_outcome is ExpectedOutcome.VERIFY_FIRST
    elif t.feasible_total == 0:
        assert t.expected_outcome is ExpectedOutcome.ESCALATE
    else:
        assert t.expected_outcome is ExpectedOutcome.TRANSFER_POSSIBLE


def test_world_contains_evidence_for_the_stated_root_cause(sc) -> None:  # type: ignore[no-untyped-def]
    w, t = sc.world, sc.truth
    r, med = t.recipient_id, t.medicine_id
    orders = [p for p in w.procurement if p.to_node_id == r]
    if t.root_cause is RootCause.DELAYED_REPLENISHMENT:
        overdue = [
            p for p in w.procurement if p.status is OrderStatus.OPEN and p.expected_at < w.now
        ]
        assert overdue, "needs an overdue open order as evidence"
    elif t.root_cause is RootCause.DEMAND_SPIKE:
        recent = avg_daily_use(w, r, med, 14)
        older = [c for c in w.consumption if c.facility_id == r and c.medicine_id == med][:-2]
        assert recent >= 2 * (sum(c.quantity for c in older) / sum(c.days for c in older))
    elif t.root_cause is RootCause.RECORD_ERROR:
        reading = max(
            b.provenance.as_of for b in w.stock if b.facility_id == r and b.medicine_id == med
        )
        assert any(p.received_at and p.received_at > reading for p in orders)
        assert IssueCode.UNRECORDED_RECEIPT in t.issues
    elif t.root_cause is RootCause.DISTRIBUTION_IMBALANCE:
        use = avg_daily_use(w, r, med, 14)
        assert any(p.status is OrderStatus.RECEIVED and p.qty_received < use * 30 for p in orders)


def test_stale_scenarios_have_old_readings_and_fresh_ones_do_not(sc) -> None:  # type: ignore[no-untyped-def]
    w, t = sc.world, sc.truth
    for s in t.sources:
        age = reading_age_days(w, s.facility_id, t.medicine_id)
        assert (age > t.policy.freshness_days) == (IssueCode.STALE_READING in s.issues)


def test_hand_checked_numbers_for_four_scenarios() -> None:
    """Pinned by hand, independent of the oracle: if these change, review the docs too."""
    s01 = build_scenario("s01-clean-transfer").truth
    assert (s01.need_qty, s01.feasible_total, s01.expected_urgency) == (560, 4500, Urgency.CRITICAL)
    s04 = build_scenario("s04-near-expiry").truth
    assert {s.facility_id: s.transferable_qty for s in s04.sources} == {
        "chc-01": 300,
        "wh-01": 3600,
    }
    s06 = build_scenario("s06-no-feasible-source").truth
    assert (s06.feasible_total, s06.expected_outcome) == (0, ExpectedOutcome.ESCALATE)
    s07 = build_scenario("s07-false-alarm").truth
    assert (s07.classification, s07.physically_genuine_shortage) == (
        Classification.ALERT_NEEDS_VERIFICATION,
        False,
    )


def test_scenarios_differ_from_baseline_only_where_injected() -> None:
    """Injection must not disturb unrelated facilities (keeps scenarios comparable)."""
    from aushadhi_relay.synth import build_baseline_world

    base = build_baseline_world()
    w = build_scenario("s01-clean-transfer").world
    untouched = lambda world: {  # noqa: E731
        (b.facility_id, b.medicine_id, b.batch_no, b.quantity)
        for b in world.stock
        if b.medicine_id != "med-amoxicillin-500"
    }
    assert untouched(w) == untouched(base)
    assert w.now - base.now == timedelta(0)


def test_cli_list_and_truth_roundtrip(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_main(["list"]) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == len(ALL_SCENARIO_IDS)
    assert cli_main(["truth", "--scenario", "s03-stale-source"]) == 0
    t = GroundTruth.model_validate(json.loads(capsys.readouterr().out))
    assert t.scenario_id == "s03-stale-source"
