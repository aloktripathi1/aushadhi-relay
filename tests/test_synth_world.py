from __future__ import annotations

import itertools
from collections import Counter
from datetime import timedelta

from aushadhi_relay.domain import FacilityType
from aushadhi_relay.synth import WorldConfig, build_baseline_world
from aushadhi_relay.synth.world import HISTORY_WEEKS

WORLD = build_baseline_world()


def test_same_seed_gives_identical_world_and_different_seed_differs() -> None:
    assert build_baseline_world(WorldConfig(seed=42)) == WORLD
    assert build_baseline_world(WorldConfig(seed=43)) != WORLD


def test_district_shape_and_catalogue() -> None:
    kinds = Counter(f.type for f in WORLD.facilities)
    assert kinds == {FacilityType.WAREHOUSE: 1, FacilityType.CHC: 5, FacilityType.PHC: 25}
    assert len(WORLD.medicines) == 30
    assert len({m.id for m in WORLD.medicines}) == 30


def test_hierarchy_phc_to_chc_to_warehouse() -> None:
    by_id = {f.id: f for f in WORLD.facilities}
    for f in WORLD.facilities:
        if f.type is FacilityType.PHC:
            assert f.parent_id and by_id[f.parent_id].type is FacilityType.CHC
        elif f.type is FacilityType.CHC:
            assert f.parent_id == "wh-01"
        else:
            assert f.parent_id is None


def test_everything_is_labelled_synthetic_and_timezone_aware() -> None:
    for rec in (*WORLD.stock, *WORLD.consumption, *WORLD.procurement):
        assert rec.provenance.kind.value == "synthetic"
        assert rec.provenance.as_of.utcoffset() == timedelta(0)
        assert rec.provenance.as_of <= WORLD.now  # nothing is "from the future"


def test_no_expired_batches_and_only_edl_medicines_at_facilities() -> None:
    meds = {m.id: m for m in WORLD.medicines}
    types = {f.id: f.type for f in WORLD.facilities}
    for b in WORLD.stock:
        assert not b.is_expired(WORLD.now.date())
        t = types[b.facility_id]
        if t is not FacilityType.WAREHOUSE:
            assert t in meds[b.medicine_id].edl_tiers, (
                f"{b.facility_id} should not stock {b.medicine_id}"
            )


def test_quantities_are_whole_packs() -> None:
    meds = {m.id: m for m in WORLD.medicines}
    assert all(b.quantity % meds[b.medicine_id].pack_size == 0 for b in WORLD.stock)


def test_unique_keys() -> None:
    keys = [(b.facility_id, b.medicine_id, b.batch_no, b.provenance.as_of) for b in WORLD.stock]
    assert len(keys) == len(set(keys))
    ids = [p.order_id for p in WORLD.procurement]
    assert len(ids) == len(set(ids))


def test_consumption_is_twelve_aligned_weekly_records_ending_yesterday() -> None:
    pairs = Counter((c.facility_id, c.medicine_id) for c in WORLD.consumption)
    assert set(pairs.values()) == {HISTORY_WEEKS}
    yesterday = WORLD.now.date() - timedelta(days=1)
    for (fac, med), _ in pairs.items():
        recs = sorted(
            (c for c in WORLD.consumption if (c.facility_id, c.medicine_id) == (fac, med)),
            key=lambda c: c.period_end,
        )
        assert recs[-1].period_end == yesterday
        assert all(r.days == 7 for r in recs)
        assert all(
            b.period_start - a.period_end == timedelta(days=1) for a, b in itertools.pairwise(recs)
        )


def test_every_stocked_pair_has_consumption_history() -> None:
    stocked = {(b.facility_id, b.medicine_id) for b in WORLD.stock}
    used = {(c.facility_id, c.medicine_id) for c in WORLD.consumption}
    assert stocked == used
