from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from aushadhi_relay.domain import OrderStatus, ProcurementRecord, Provenance, ProvenanceKind

T = datetime(2026, 12, 1, tzinfo=UTC)
PROV = Provenance(source="s", kind=ProvenanceKind.SYNTHETIC, as_of=T, confidence=0.9)


def order(**kw: object) -> ProcurementRecord:
    base: dict[str, object] = dict(
        order_id="o1",
        medicine_id="m",
        to_node_id="n",
        qty_ordered=100,
        ordered_at=T - timedelta(days=10),
        expected_at=T - timedelta(days=2),
        status=OrderStatus.OPEN,
        provenance=PROV,
    )
    return ProcurementRecord(**{**base, **kw})  # type: ignore[arg-type]


def test_valid_open_partial_received_and_cancelled() -> None:
    order()
    order(status=OrderStatus.PARTIALLY_RECEIVED, qty_received=40, received_at=T)
    order(status=OrderStatus.RECEIVED, qty_received=100, received_at=T)
    order(status=OrderStatus.CANCELLED)


@pytest.mark.parametrize(
    "kw",
    [
        dict(qty_received=5),  # open but already received something
        dict(status=OrderStatus.RECEIVED, qty_received=50, received_at=T),  # not full
        dict(status=OrderStatus.RECEIVED, qty_received=100),  # no receipt time
        dict(
            status=OrderStatus.PARTIALLY_RECEIVED, qty_received=100, received_at=T
        ),  # actually full
        dict(
            qty_received=101, status=OrderStatus.PARTIALLY_RECEIVED, received_at=T
        ),  # over-received
        dict(expected_at=T - timedelta(days=11)),  # expected before ordered
        dict(qty_ordered=0),
    ],
)
def test_inconsistent_orders_are_rejected(kw: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        order(**kw)
