from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aushadhi_relay.db.repository import InventoryRepository
from aushadhi_relay.domain import (
    Commitment,
    ConsumptionRecord,
    Criticality,
    Facility,
    FacilityType,
    Medicine,
    Provenance,
    ProvenanceKind,
    StockBatch,
    StockStatus,
)

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)


def prov(
    at: datetime = T0, kind: ProvenanceKind = ProvenanceKind.SYNTHETIC, c: float = 0.9
) -> Provenance:
    return Provenance(source="synthetic-generator", kind=kind, as_of=at, confidence=c)


WH = Facility(
    id="wh-1",
    name="District Store",
    type=FacilityType.WAREHOUSE,
    district="d1",
    latitude=26.85,
    longitude=80.95,
)
CHC = Facility(id="chc-1", name="CHC One", type=FacilityType.CHC, district="d1", parent_id="wh-1")
PHC = Facility(id="phc-1", name="PHC One", type=FacilityType.PHC, district="d1", parent_id="chc-1")
MED = Medicine(
    id="med-1",
    name="Paracetamol",
    form="tablet",
    strength="500 mg",
    pack_size=10,
    criticality=Criticality.ESSENTIAL,
    edl_tiers=frozenset({FacilityType.PHC, FacilityType.CHC}),
)


@pytest.fixture
def repo(session: Session) -> InventoryRepository:
    r = InventoryRepository(session)
    # Deliberately passed child-first: the repository must order inserts by parent dependency.
    r.add_facilities([PHC, CHC, WH])
    r.add_medicines([MED])
    return r


def stock(batch: str, qty: int, at: datetime = T0, fac: str = "phc-1", **kw: object) -> StockBatch:
    base: dict[str, object] = dict(
        facility_id=fac,
        medicine_id="med-1",
        batch_no=batch,
        quantity=qty,
        expiry=date(2027, 6, 30),
        provenance=prov(at),
    )
    return StockBatch(**{**base, **kw})  # type: ignore[arg-type]


def test_facility_and_medicine_roundtrip_exactly(repo: InventoryRepository) -> None:
    assert repo.get_facility("wh-1") == WH
    assert repo.get_facility("phc-1") == PHC
    assert repo.get_medicine("med-1") == MED  # includes the frozenset of EDL tiers
    assert repo.get_facility("nope") is None
    assert [f.id for f in repo.list_facilities(FacilityType.PHC)] == ["phc-1"]


def test_unknown_parent_is_reported_clearly(session: Session) -> None:
    with pytest.raises(ValueError, match="unknown parents"):
        InventoryRepository(session).add_facilities([PHC])


def test_stock_roundtrip_preserves_provenance_and_status(repo: InventoryRepository) -> None:
    b = stock("B1", 120, status=StockStatus.QUARANTINED)
    repo.add_stock([b])
    assert repo.current_stock("phc-1", "med-1") == [b]


def test_current_stock_is_latest_reading_per_batch(repo: InventoryRepository) -> None:
    repo.add_stock(
        [stock("B1", 100, T0), stock("B1", 60, T0 + timedelta(days=2)), stock("B2", 30, T0)]
    )
    got = {b.batch_no: b.quantity for b in repo.current_stock("phc-1", "med-1")}
    assert got == {"B1": 60, "B2": 30}


def test_known_at_reconstructs_past_beliefs(repo: InventoryRepository) -> None:
    repo.add_stock([stock("B1", 100, T0), stock("B1", 60, T0 + timedelta(days=2))])
    past = repo.current_stock("phc-1", "med-1", known_at=T0 + timedelta(days=1))
    assert [b.quantity for b in past] == [100]
    assert repo.current_stock("phc-1", "med-1", known_at=T0 - timedelta(days=1)) == []


def test_history_keeps_every_reading_in_order(repo: InventoryRepository) -> None:
    repo.add_stock([stock("B1", 60, T0 + timedelta(days=2)), stock("B1", 100, T0)])
    hist = repo.stock_history("phc-1", "med-1", "B1")
    assert [h.quantity for h in hist] == [100, 60]


def test_same_batch_same_instant_is_rejected_not_overwritten(repo: InventoryRepository) -> None:
    repo.add_stock([stock("B1", 100)])
    with pytest.raises(IntegrityError):
        repo.add_stock([stock("B1", 999)])


def test_stock_is_filterable_by_facility(repo: InventoryRepository) -> None:
    repo.add_stock([stock("B1", 10, fac="phc-1"), stock("B9", 500, fac="wh-1")])
    assert {b.facility_id for b in repo.current_stock(medicine_id="med-1")} == {"phc-1", "wh-1"}
    assert [b.facility_id for b in repo.current_stock("wh-1")] == ["wh-1"]


def test_consumption_roundtrip_and_since_filter(repo: InventoryRepository) -> None:
    old = ConsumptionRecord(
        facility_id="phc-1",
        medicine_id="med-1",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 7),
        quantity=70,
        provenance=prov(),
    )
    new = ConsumptionRecord(
        facility_id="phc-1",
        medicine_id="med-1",
        period_start=date(2026, 11, 20),
        period_end=date(2026, 11, 26),
        quantity=140,
        provenance=prov(),
    )
    repo.add_consumption([new, old])
    assert repo.consumption("phc-1", "med-1") == [old, new]  # ordered by period
    assert repo.consumption("phc-1", "med-1", since=date(2026, 11, 1)) == [new]


def test_active_commitments_exclude_expired_ones(repo: InventoryRepository) -> None:
    now = T0 + timedelta(days=10)
    open_ended = Commitment(node_id="chc-1", medicine_id="med-1", quantity=50, reason="programme")
    future = Commitment(
        node_id="chc-1",
        medicine_id="med-1",
        quantity=20,
        reason="transfer",
        until=now + timedelta(days=1),
    )
    lapsed = Commitment(
        node_id="chc-1",
        medicine_id="med-1",
        quantity=99,
        reason="old",
        until=now - timedelta(days=1),
    )
    repo.add_commitments([open_ended, future, lapsed])
    active = repo.active_commitments("chc-1", "med-1", at=now)
    assert sorted(c.quantity for c in active) == [20, 50]
