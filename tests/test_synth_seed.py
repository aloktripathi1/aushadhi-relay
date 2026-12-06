from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aushadhi_relay.db.models import FacilityRow, StockSnapshotRow
from aushadhi_relay.db.repository import InventoryRepository
from aushadhi_relay.synth import build_baseline_world, build_scenario, reset_tables, seed_world


def test_baseline_seeds_and_reads_back_identically(session: Session) -> None:
    world = build_baseline_world()
    seed_world(session, world)
    repo = InventoryRepository(session)
    assert len(repo.list_facilities()) == 31
    assert len(repo.list_medicines()) == 30
    assert session.scalar(select(func.count()).select_from(StockSnapshotRow)) == len(world.stock)
    # a spot check: one facility's current stock equals what was generated
    fac, med = "phc-02-03", "med-paracetamol-500"
    want = sorted(
        (b for b in world.stock if (b.facility_id, b.medicine_id) == (fac, med)),
        key=lambda b: b.batch_no,
    )
    assert repo.current_stock(fac, med) == want


def test_scenario_roundtrips_through_the_database(session: Session) -> None:
    sc = build_scenario("s05-reserved-stock")
    seed_world(session, sc.world)
    repo = InventoryRepository(session)
    med = sc.truth.medicine_id
    assert [b.quantity for b in repo.current_stock("phc-01-01", med)] == [40]
    commitments = repo.active_commitments("chc-01", med, at=sc.world.now)
    assert [c.quantity for c in commitments] == [800]
    orders = repo.procurement("phc-01-01", med)
    assert [o.status.value for o in orders] == ["open"]


def test_reset_clears_everything_so_reseeding_works(session: Session) -> None:
    seed_world(session, build_scenario("s01-clean-transfer").world)
    reset_tables(session)
    assert session.scalar(select(func.count()).select_from(FacilityRow)) == 0
    seed_world(session, build_scenario("s02-demand-spike").world)  # no primary-key clash
    assert session.scalar(select(func.count()).select_from(FacilityRow)) == 31
