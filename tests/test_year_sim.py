"""The district-year simulator (D-059): determinism, conservation, physical invariants, and the
independence of its ground truth from the rules it is used to score."""

from __future__ import annotations

from datetime import UTC, date, timedelta
from pathlib import Path

import pytest

from aushadhi_relay.domain import FacilityType, RootCause
from aushadhi_relay.evals.year import run_year_eval
from aushadhi_relay.synth import year as year_mod
from aushadhi_relay.synth.year import (
    YearConfig,
    YearRun,
    _Batch,
    _merge,
    _take,
    medicine_group,
    season_factor,
    simulate_year,
)

SMALL = YearConfig(seed=3, days=63, n_outbreaks=4, n_supplier_delays=4)


@pytest.fixture(scope="module")
def run() -> YearRun:
    return simulate_year(SMALL)


def test_same_config_gives_the_same_year(run: YearRun) -> None:
    again = simulate_year(SMALL)
    assert [
        (e.facility_id, e.medicine_id, e.start, e.unmet_units, e.cause) for e in run.episodes
    ] == [(e.facility_id, e.medicine_id, e.start, e.unmet_units, e.cause) for e in again.episodes]
    d = min(run.snapshots)
    assert run.snapshots[d].stock == again.snapshots[d].stock
    assert run.snapshots[d].notes == again.snapshots[d].notes


def test_a_different_seed_gives_a_different_year(run: YearRun) -> None:
    other = simulate_year(YearConfig(seed=4, days=63, n_outbreaks=4, n_supplier_delays=4))
    assert run.conservation != other.conservation


def test_every_unit_is_accounted_for(run: YearRun) -> None:
    c = run.conservation
    assert c["initial"] + c["supplier_received"] == (
        c["dispensed"] + c["expired"] + c["on_hand"] + c["in_transit"]
    )


def test_snapshots_are_mondays_with_aware_utc_times(run: YearRun) -> None:
    assert len(run.snapshots) == SMALL.days // 7
    for day, world in run.snapshots.items():
        assert day.weekday() == 0 and day >= SMALL.start
        assert world.now.tzinfo is UTC and world.now.date() == day
        assert all(b.provenance.as_of <= world.now for b in world.stock)


def test_the_shelf_is_never_negative_and_reports_can_be_wrong(run: YearRun) -> None:
    assert all(q >= 0 for p in run._pairs.values() for q in p.end_qty)
    # the reported layer differs from the shelf somewhere (lag, error, faults): it is not a copy
    day = max(run.snapshots)
    world = run.snapshots[day]
    reported: dict[tuple[str, str], int] = {}
    for b in world.stock:
        reported[(b.facility_id, b.medicine_id)] = (
            reported.get((b.facility_id, b.medicine_id), 0) + b.quantity
        )
    assert any(
        reported[k] != run.physical_qty(k[0], k[1], day - timedelta(days=1)) for k in reported
    )


def test_consumption_is_what_was_dispensed_not_what_was_wanted(run: YearRun) -> None:
    # a stock-out hides demand: unmet demand never appears in the consumption records
    day = max(run.snapshots)
    world = run.snapshots[day]
    for (fid, mid), pair in run._pairs.items():
        if pair.facility.type is FacilityType.WAREHOUSE:
            continue
        rec = [c for c in world.consumption if c.facility_id == fid and c.medicine_id == mid]
        assert len(rec) == 12
        i = (day - run._origin).days
        newest_week = sum(pair.dispensed[i - 7 : i])
        assert max(rec, key=lambda c: c.period_end).quantity in (
            newest_week,
            0,
        )  # 0: a missing return


def test_episodes_are_well_formed(run: YearRun) -> None:
    assert run.episodes, "a year with outbreaks and supplier delays should have stock-outs"
    for e in run.episodes:
        assert e.end >= e.start and isinstance(e.cause, RootCause)
        if e.stockout:
            assert e.unmet_units > 0


def test_the_truth_is_generated_without_the_rules_it_scores() -> None:
    """The answer key must not be produced by the classifier under test (circularity, docs/05)."""
    src = Path(year_mod.__file__).read_text()
    for forbidden in ("rootcause", "infer_root_cause", "assess_shortage", "plan_case"):
        assert forbidden not in src


def test_seasons_and_groups() -> None:
    peak = season_factor("med-ors-sachet", 225)
    assert peak > 2.0 and season_factor("med-ors-sachet", 45) < 1.2
    assert season_factor("med-metformin-500", 225) == 1.0
    assert (
        medicine_group("med-zinc-20") == "diarrhoeal"
        and medicine_group("med-metformin-500") is None
    )


def test_dispensing_takes_the_earliest_expiry_first() -> None:
    batches = [_Batch("B2", 10, date(2027, 6, 1)), _Batch("B1", 10, date(2027, 1, 1))]
    taken = _take(batches, 15)
    assert [(b.batch_no, b.qty) for b in taken] == [("B1", 10), ("B2", 5)]
    assert [(b.batch_no, b.qty) for b in batches] == [("B2", 5)]


def test_merging_a_delivery_extends_a_matching_batch() -> None:
    have = [_Batch("B1", 4, date(2027, 1, 1))]
    _merge(have, [_Batch("B1", 6, date(2027, 1, 1)), _Batch("B9", 1, date(2028, 1, 1))])
    assert sorted((b.batch_no, b.qty) for b in have) == [("B1", 10), ("B9", 1)]


def test_the_evaluation_accounts_for_every_stockout_it_scores(run: YearRun) -> None:
    report = run_year_eval(run, weeks=2)
    assert report.snapshots == 2
    scored = [e for e in run.episodes if e.stockout and e.start >= min(run.snapshots)]
    assert sum(report.detection.values()) == len(scored) == report.stockouts
    assert sum(report.flag_precision.values()) == report.flagged
    assert report.pair_weeks == 2 * sum(1 for k in run._pairs if k[0] != "wh-01")


def test_the_seed_command_refuses_a_week_outside_the_year(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from aushadhi_relay.synth.__main__ import main

    assert main(["seed", "--year-week", "99"]) == 2
    assert "1..52" in capsys.readouterr().err
