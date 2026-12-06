from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from aushadhi_relay.domain import (
    Commitment,
    ConsumptionRecord,
    Facility,
    FacilityType,
    Medicine,
    Provenance,
    ProvenanceKind,
    StockBatch,
    StockStatus,
)

PROV = Provenance(
    source="synthetic-generator",
    kind=ProvenanceKind.SYNTHETIC,
    as_of=datetime(2026, 12, 1, tzinfo=UTC),
    confidence=0.8,
)


def batch(**kw: object) -> StockBatch:
    base: dict[str, object] = dict(
        facility_id="phc-1",
        medicine_id="med-1",
        batch_no="B1",
        quantity=100,
        expiry=date(2027, 6, 30),
        provenance=PROV,
    )
    return StockBatch(**{**base, **kw})  # type: ignore[arg-type]


def test_stock_batch_defaults_and_expiry() -> None:
    b = batch()
    assert b.status is StockStatus.AVAILABLE
    assert not b.is_expired(date(2027, 6, 29))
    assert b.is_expired(date(2027, 6, 30))  # expiry date itself is treated as unusable


def test_negative_quantity_rejected() -> None:
    with pytest.raises(ValidationError):
        batch(quantity=-1)


def test_zero_quantity_allowed_for_batch_but_not_commitment() -> None:
    assert batch(quantity=0).quantity == 0
    with pytest.raises(ValidationError):
        Commitment(node_id="chc-1", medicine_id="med-1", quantity=0, reason="reserved")


def test_blank_identifiers_rejected() -> None:
    with pytest.raises(ValidationError):
        batch(batch_no="   ")


def test_facility_needs_both_coordinates_and_no_self_parent() -> None:
    with pytest.raises(ValidationError):
        Facility(id="phc-1", name="PHC 1", type=FacilityType.PHC, district="d1", latitude=26.8)
    with pytest.raises(ValidationError):
        Facility(id="phc-1", name="PHC 1", type=FacilityType.PHC, district="d1", parent_id="phc-1")
    ok = Facility(
        id="phc-1",
        name="PHC 1",
        type=FacilityType.PHC,
        district="d1",
        parent_id="chc-1",
        latitude=26.8,
        longitude=80.9,
    )
    assert ok.parent_id == "chc-1"


def test_facility_coordinate_ranges() -> None:
    with pytest.raises(ValidationError):
        Facility(id="x", name="X", type=FacilityType.PHC, district="d", latitude=91, longitude=0)


def test_consumption_period_validation_and_days() -> None:
    with pytest.raises(ValidationError):
        ConsumptionRecord(
            facility_id="a",
            medicine_id="m",
            period_start=date(2026, 1, 10),
            period_end=date(2026, 1, 9),
            quantity=5,
            provenance=PROV,
        )
    rec = ConsumptionRecord(
        facility_id="a",
        medicine_id="m",
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 7),
        quantity=70,
        provenance=PROV,
    )
    assert rec.days == 7  # inclusive of both ends


def test_medicine_pack_size_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        Medicine(id="m", name="Paracetamol", form="tablet", strength="500 mg", pack_size=0)
