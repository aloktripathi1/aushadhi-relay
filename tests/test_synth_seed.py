from __future__ import annotations

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from aushadhi_relay.db.models import FacilityRow, StockSnapshotRow
from aushadhi_relay.db.repository import InventoryRepository
from aushadhi_relay.db.session import session_scope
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


# ------------------------------------------------ the CLI's production-safe options
def test_cli_if_empty_seeds_once_and_never_resets(
    engine: Engine, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from aushadhi_relay.synth.__main__ import main
    from conftest import TEST_DB_URL

    with session_scope(engine) as s:
        reset_tables(s)
    try:
        args = ["seed", "--scenario", "s09-note-reserves-stock", "--database-url", TEST_DB_URL]
        assert main([*args, "--if-empty"]) == 0
        assert "seeded s09-note-reserves-stock" in capsys.readouterr().out
        assert main([*args, "--if-empty"]) == 0
        assert "nothing to do" in capsys.readouterr().out
        # an empty-guard and a reset together make no sense, so refuse
        assert main([*args, "--if-empty", "--reset"]) == 2
        # in production a reset is refused outright
        monkeypatch.setenv("ENVIRONMENT", "production")
        assert main([*args, "--reset"]) == 2
        assert "refusing" in capsys.readouterr().err
        with session_scope(engine) as s:
            assert InventoryRepository(s).list_facilities()  # data survived both refusals
    finally:
        with session_scope(engine) as s:
            reset_tables(s)
