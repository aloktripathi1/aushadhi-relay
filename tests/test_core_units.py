from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from aushadhi_relay.core.assess import assess_shortage, urgency_for
from aushadhi_relay.core.consumption import estimate_daily_use
from aushadhi_relay.core.eligibility import assess_source
from aushadhi_relay.core.geo import distance_km, transit_hours
from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.core.stock import ceil_to_pack, floor_to_pack, latest_readings
from aushadhi_relay.domain import (
    Classification,
    Commitment,
    ConsumptionRecord,
    Eligibility,
    Facility,
    FacilityType,
    IssueCode,
    Medicine,
    Provenance,
    ProvenanceKind,
    StockBatch,
    Urgency,
)
from aushadhi_relay.policy import Policy, PolicyProvenance, load_policy
from aushadhi_relay.synth.truth import ScenarioPolicy

NOW = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
POLICY = load_policy()
MED = Medicine(id="m", name="Drug", form="tablet", strength="1 mg", pack_size=10)
PHC = Facility(id="phc", name="P", type=FacilityType.PHC, district="d", parent_id="chc")
CHC = Facility(id="chc", name="C", type=FacilityType.CHC, district="d", parent_id="wh")


def prov(lag: float = 0.0) -> Provenance:
    return Provenance(
        source="t", kind=ProvenanceKind.SYNTHETIC, as_of=NOW - timedelta(days=lag), confidence=0.9
    )


def cons(fac: str, start: date, end: date, qty: int) -> ConsumptionRecord:
    return ConsumptionRecord(
        facility_id=fac,
        medicine_id="m",
        period_start=start,
        period_end=end,
        quantity=qty,
        provenance=prov(),
    )


def weekly(
    fac: str, per_week: int, weeks: int = 12, *, ending: date | None = None
) -> list[ConsumptionRecord]:
    last = ending or NOW.date() - timedelta(days=1)
    out = []
    for i in range(weeks):
        end = last - timedelta(days=7 * i)
        out.append(cons(fac, end - timedelta(days=6), end, per_week))
    return out


def batch(fac: str, no: str, qty: int, days: int = 400, lag: float = 0) -> StockBatch:
    return StockBatch(
        facility_id=fac,
        medicine_id="m",
        batch_no=no,
        quantity=qty,
        expiry=NOW.date() + timedelta(days=days),
        provenance=prov(lag),
    )


def inputs(**kw: object) -> CaseInputs:
    base: dict[str, object] = dict(
        now=NOW,
        recipient=PHC,
        medicine=MED,
        facilities={"phc": PHC, "chc": CHC},
        stock=[],
        consumption=[],
        commitments=[],
        procurement=[],
    )
    return CaseInputs(**{**base, **kw})  # type: ignore[arg-type]


# ---------------------------------------------------------------- consumption
def test_use_estimate_matches_aligned_weeks() -> None:
    est = estimate_daily_use(weekly("phc", 140), now=NOW, window_days=14)
    assert est is not None
    assert (est.avg_daily, est.covered_days, est.complete) == (20.0, 14, True)


def test_use_window_ignores_older_records() -> None:
    window_start = NOW.date() - timedelta(days=14)
    older = weekly("phc", 140, 10, ending=window_start - timedelta(days=1))  # strictly before
    recent = weekly("phc", 700, 2)  # the last 14 days, 100/day
    est = estimate_daily_use([*older, *recent], now=NOW, window_days=14)
    assert est is not None and est.avg_daily == 100.0 and est.covered_days == 14


def test_incomplete_history_divides_by_days_covered_not_window() -> None:
    one_week = weekly("phc", 140, 1)  # only 7 of the 14 days are known
    est = estimate_daily_use(one_week, now=NOW, window_days=14)
    assert est is not None
    assert est.avg_daily == 20.0  # NOT 10.0: missing data must not deflate demand
    assert est.covered_days == 7 and not est.complete


def test_record_straddling_the_window_edge_is_prorated() -> None:
    # a 14-day record at 10/day, of which only the last 7 days fall in a 7-day window
    rec = cons("phc", NOW.date() - timedelta(days=14), NOW.date() - timedelta(days=1), 140)
    est = estimate_daily_use([rec], now=NOW, window_days=7)
    assert est is not None and est.avg_daily == 10.0


def test_no_overlapping_records_gives_none() -> None:
    old = [cons("phc", date(2020, 1, 1), date(2020, 1, 7), 70)]
    assert estimate_daily_use(old, now=NOW, window_days=14) is None
    assert estimate_daily_use([], now=NOW, window_days=14) is None


# ---------------------------------------------------------------- small helpers
def test_pack_rounding() -> None:
    assert floor_to_pack(99, 10) == 90 and floor_to_pack(-5, 10) == 0
    assert (
        ceil_to_pack(91, 10) == 100 and ceil_to_pack(-3, 10) == 0 and ceil_to_pack(100, 10) == 100
    )


def test_latest_readings_picks_newest_and_respects_known_at() -> None:
    old, new = batch("phc", "B", 100, lag=5), batch("phc", "B", 60, lag=1)
    assert [b.quantity for b in latest_readings([old, new])] == [60]
    assert [b.quantity for b in latest_readings([old, new], known_at=NOW - timedelta(days=3))] == [
        100
    ]


def test_distance_is_plausible_and_none_without_coordinates() -> None:
    lko = Facility(
        id="a", name="A", type=FacilityType.CHC, district="d", latitude=26.8467, longitude=80.9462
    )
    knp = Facility(
        id="b", name="B", type=FacilityType.CHC, district="d", latitude=26.4499, longitude=80.3319
    )
    km = distance_km(lko, knp)
    assert km is not None and 70 < km < 90  # Lucknow-Kanpur is roughly 75-80 km in a straight line
    assert distance_km(lko, PHC) is None
    assert transit_hours(60, POLICY) == pytest.approx(60 / 30 + 4)


# ---------------------------------------------------------------- urgency bands
@pytest.mark.parametrize(
    ("cover", "want"),
    [
        (0, Urgency.CRITICAL),
        (3, Urgency.CRITICAL),
        (3.01, Urgency.HIGH),
        (7, Urgency.HIGH),
        (7.01, Urgency.MEDIUM),
        (14, Urgency.MEDIUM),
        (14.01, Urgency.LOW),
    ],
)
def test_urgency_band_edges(cover: float, want: Urgency) -> None:
    assert urgency_for(cover, POLICY) is want


# ---------------------------------------------------------------- assessment edge cases
def test_healthy_facility_is_no_shortage_and_needs_nothing() -> None:
    a = assess_shortage(
        inputs(stock=[batch("phc", "B", 1000)], consumption=weekly("phc", 140)), POLICY
    )
    assert (a.classification, a.need_qty) == (Classification.NO_SHORTAGE, 0)


def test_no_consumption_data_is_an_alert_not_a_guess() -> None:
    a = assess_shortage(inputs(stock=[batch("phc", "B", 50)]), POLICY)
    assert a.classification is Classification.ALERT_NEEDS_VERIFICATION
    assert a.urgency is None and a.reported_cover_days is None
    assert IssueCode.INSUFFICIENT_CONSUMPTION_DATA in a.issues


def test_zero_demand_is_not_a_shortage() -> None:
    a = assess_shortage(inputs(stock=[batch("phc", "B", 0)], consumption=weekly("phc", 0)), POLICY)
    assert a.classification is Classification.NO_SHORTAGE


def test_missing_stock_record_is_an_alert() -> None:
    a = assess_shortage(inputs(consumption=weekly("phc", 140)), POLICY)
    assert a.classification is Classification.ALERT_NEEDS_VERIFICATION
    assert IssueCode.NO_STOCK_DATA in a.issues


def test_stale_reading_with_ample_cover_is_still_no_shortage() -> None:
    a = assess_shortage(
        inputs(stock=[batch("phc", "B", 1000, lag=20)], consumption=weekly("phc", 140)), POLICY
    )
    assert a.classification is Classification.NO_SHORTAGE
    assert IssueCode.STALE_READING in a.issues  # still recorded as an issue


# ---------------------------------------------------------------- source eligibility edge cases
def test_source_without_demand_data_gives_nothing() -> None:
    s = assess_source(inputs(stock=[batch("chc", "B", 5000)]), CHC, POLICY)
    assert s.transferable_qty == 0 and s.eligibility is Eligibility.INELIGIBLE
    assert IssueCode.INSUFFICIENT_CONSUMPTION_DATA in s.issues


def test_expired_commitments_do_not_count() -> None:
    live = Commitment(node_id="chc", medicine_id="m", quantity=500, reason="x")
    lapsed = Commitment(
        node_id="chc", medicine_id="m", quantity=999, reason="y", until=NOW - timedelta(days=1)
    )
    base = dict(stock=[batch("chc", "B", 5000)], consumption=weekly("chc", 700))
    s = assess_source(inputs(**base, commitments=[live, lapsed]), CHC, POLICY)
    assert s.committed_qty == 500
    assert s.transferable_qty == 5000 - 500 - 2100


def test_stale_source_with_nothing_to_give_is_ineligible_not_needs_verification() -> None:
    s = assess_source(
        inputs(stock=[batch("chc", "B", 1000, lag=30)], consumption=weekly("chc", 700)), CHC, POLICY
    )
    assert s.eligibility is Eligibility.INELIGIBLE  # verifying cannot create stock it does not have


def test_calc_string_shows_the_arithmetic() -> None:
    s = assess_source(
        inputs(stock=[batch("chc", "B", 3000)], consumption=weekly("chc", 700)), CHC, POLICY
    )
    assert "usable 3000" in s.calc and "protected 2100" in s.calc and "-> 900" in s.calc


# ---------------------------------------------------------------- policy
def test_default_policy_is_labelled_synthetic() -> None:
    assert POLICY.provenance is PolicyProvenance.SYNTHETIC
    assert "NOT an official" in POLICY.citation


def test_policy_rejects_bad_thresholds_and_missing_tiers() -> None:
    data = POLICY.model_dump(mode="json")
    with pytest.raises(ValidationError):
        Policy.model_validate({**data, "urgency_critical_days": 9})  # not below 'high'
    with pytest.raises(ValidationError):
        Policy.model_validate({**data, "protect_days": {"chc": 21}})  # tiers missing


def test_policy_file_agrees_with_scenario_ground_truth_assumptions() -> None:
    """Guards against drift: the shipped policy must reproduce the policy the answer key used."""
    sp = ScenarioPolicy()
    for field in (
        "consumption_window_days",
        "urgency_critical_days",
        "urgency_high_days",
        "urgency_medium_days",
        "target_cover_days",
        "min_shelf_life_days",
        "transit_days",
        "freshness_days",
    ):
        assert getattr(POLICY, field) == getattr(sp, field), field
    assert POLICY.protect_days[FacilityType.CHC] == sp.source_protect_days
    assert POLICY.protect_days[FacilityType.WAREHOUSE] == sp.source_protect_days
