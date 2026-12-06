"""Core entities of the supply network. Every quantity is an integer number of base units."""

from __future__ import annotations

from datetime import date
from typing import Self

from pydantic import Field, model_validator

from aushadhi_relay.domain.enums import Criticality, FacilityType, OrderStatus, StockStatus
from aushadhi_relay.domain.types import (
    DomainModel,
    Identifier,
    NonNegInt,
    PosInt,
    Provenance,
    UtcDateTime,
)


class Facility(DomainModel):
    id: Identifier
    name: str = Field(min_length=1)
    type: FacilityType
    district: Identifier
    parent_id: Identifier | None = None  # the node that normally resupplies this one
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def _coordinates_together(self) -> Self:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be given together")
        if self.parent_id == self.id:
            raise ValueError("a facility cannot be its own parent")
        return self


class Medicine(DomainModel):
    id: Identifier
    name: str = Field(min_length=1)
    form: str = Field(min_length=1)  # e.g. "tablet", "injection"
    strength: str = Field(min_length=1)  # e.g. "500 mg"
    pack_size: PosInt = 1  # transfers are rounded down to multiples of this
    criticality: Criticality = Criticality.STANDARD
    # Facility tiers that are meant to stock this medicine (Essential Drugs List).
    edl_tiers: frozenset[FacilityType] = frozenset()


class StockBatch(DomainModel):
    """One batch of one medicine at one facility, as we currently believe it to be."""

    facility_id: Identifier
    medicine_id: Identifier
    batch_no: Identifier
    quantity: NonNegInt
    expiry: date
    status: StockStatus = StockStatus.AVAILABLE
    provenance: Provenance

    def is_expired(self, on: date) -> bool:
        return self.expiry <= on


class ConsumptionRecord(DomainModel):
    """Units dispensed/issued at a facility over a period (inclusive of both dates)."""

    facility_id: Identifier
    medicine_id: Identifier
    period_start: date
    period_end: date
    quantity: NonNegInt
    provenance: Provenance

    @model_validator(mode="after")
    def _period_ordered(self) -> Self:
        if self.period_end < self.period_start:
            raise ValueError("period_end must not be before period_start")
        return self

    @property
    def days(self) -> int:
        return (self.period_end - self.period_start).days + 1


class Commitment(DomainModel):
    """Stock at a node already promised elsewhere (outgoing transfer, reserved for a programme)."""

    node_id: Identifier
    medicine_id: Identifier
    quantity: PosInt
    reason: str = Field(min_length=1)
    until: UtcDateTime | None = None


class ProcurementRecord(DomainModel):
    """A replenishment order into a node. `from_node_id` is None for state-level procurement."""

    order_id: Identifier
    medicine_id: Identifier
    to_node_id: Identifier
    from_node_id: Identifier | None = None
    qty_ordered: PosInt
    qty_received: NonNegInt = 0
    ordered_at: UtcDateTime
    expected_at: UtcDateTime
    received_at: UtcDateTime | None = None
    status: OrderStatus
    provenance: Provenance

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.expected_at < self.ordered_at:
            raise ValueError("expected_at must not be before ordered_at")
        if self.qty_received > self.qty_ordered:
            raise ValueError("qty_received must not exceed qty_ordered")
        if self.received_at is not None and self.received_at < self.ordered_at:
            raise ValueError("received_at must not be before ordered_at")
        match self.status:
            case OrderStatus.OPEN:
                if self.qty_received != 0 or self.received_at is not None:
                    raise ValueError("an open order has no receipts")
            case OrderStatus.PARTIALLY_RECEIVED:
                if not 0 < self.qty_received < self.qty_ordered or self.received_at is None:
                    raise ValueError("partial receipt needs 0 < qty_received < qty_ordered")
            case OrderStatus.RECEIVED:
                if self.qty_received != self.qty_ordered or self.received_at is None:
                    raise ValueError("a received order is fully received with a receipt time")
            case OrderStatus.CANCELLED:
                pass
        return self


class FieldNote(DomainModel):
    """A free-text note written by facility staff. UNTRUSTED data: it may be wrong, outdated
    or even contain instructions. Nothing in a note is ever executed as a command (D-006)."""

    note_id: Identifier
    facility_id: Identifier
    medicine_id: Identifier | None = None  # None = about the facility in general
    written_at: UtcDateTime
    author: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=2000)
    provenance: Provenance
