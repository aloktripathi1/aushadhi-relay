"""SQLAlchemy table definitions.

Design notes
- The database *re-enforces* domain rules with CHECK/FK constraints (defence in depth): even a
  bug or a hand-written SQL statement cannot store a negative quantity or a confidence of 7.
- `stock_snapshot` is append-only: the primary key includes `prov_as_of`. We keep every reading
  so reconciliation can see how a facility's reported count changed over time.
- Provenance is flattened into `prov_*` columns on each fact table.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from aushadhi_relay.domain.enums import (
    Criticality,
    FacilityType,
    OrderStatus,
    ProvenanceKind,
    StockStatus,
)


def _enum[E: type](enum_cls: E, name: str) -> Enum:
    """A VARCHAR + CHECK enum (not a native PG enum): far easier to migrate and evolve."""
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda e: [m.value for m in e],
    )


class Base(DeclarativeBase):
    pass


class FacilityRow(Base):
    __tablename__ = "facility"
    __table_args__ = (
        CheckConstraint("(latitude IS NULL) = (longitude IS NULL)", name="ck_facility_coords_pair"),
        CheckConstraint("latitude BETWEEN -90 AND 90", name="ck_facility_lat_range"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="ck_facility_lon_range"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="ck_facility_not_own_parent"),
        Index("ix_facility_type", "type"),
        Index("ix_facility_parent", "parent_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    type: Mapped[FacilityType] = mapped_column(_enum(FacilityType, "facility_type"))
    district: Mapped[str] = mapped_column(String(64))
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("facility.id"), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)


class MedicineRow(Base):
    __tablename__ = "medicine"
    __table_args__ = (CheckConstraint("pack_size > 0", name="ck_medicine_pack_size_pos"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    form: Mapped[str] = mapped_column(Text)
    strength: Mapped[str] = mapped_column(Text)
    pack_size: Mapped[int] = mapped_column(Integer, default=1)
    criticality: Mapped[Criticality] = mapped_column(_enum(Criticality, "criticality"))
    edl_tiers: Mapped[list[str]] = mapped_column(JSONB, default=list)


class _ProvenanceMixin:
    prov_source: Mapped[str] = mapped_column(String(64))
    prov_kind: Mapped[ProvenanceKind] = mapped_column(_enum(ProvenanceKind, "provenance_kind"))
    prov_as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    prov_confidence: Mapped[float] = mapped_column(Float)


class StockSnapshotRow(Base):
    """One reading of one batch. Append-only; 'current' stock is the latest reading per batch."""

    __tablename__ = "stock_snapshot"
    __table_args__ = (
        CheckConstraint("quantity >= 0", name="ck_stock_qty_nonneg"),
        CheckConstraint("prov_confidence BETWEEN 0 AND 1", name="ck_stock_conf_range"),
        Index("ix_stock_fac_med", "facility_id", "medicine_id"),
    )

    facility_id: Mapped[str] = mapped_column(ForeignKey("facility.id"), primary_key=True)
    medicine_id: Mapped[str] = mapped_column(ForeignKey("medicine.id"), primary_key=True)
    batch_no: Mapped[str] = mapped_column(String(64), primary_key=True)
    # Part of the PK: a new reading of the same batch is a new row, never an overwrite.
    prov_as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    quantity: Mapped[int] = mapped_column(BigInteger)
    expiry: Mapped[date] = mapped_column(Date)
    status: Mapped[StockStatus] = mapped_column(_enum(StockStatus, "stock_status"))
    prov_source: Mapped[str] = mapped_column(String(64))
    prov_kind: Mapped[ProvenanceKind] = mapped_column(_enum(ProvenanceKind, "provenance_kind"))
    prov_confidence: Mapped[float] = mapped_column(Float)


class ConsumptionRow(_ProvenanceMixin, Base):
    __tablename__ = "consumption"
    __table_args__ = (
        CheckConstraint("quantity >= 0", name="ck_cons_qty_nonneg"),
        CheckConstraint("period_end >= period_start", name="ck_cons_period_ordered"),
        CheckConstraint("prov_confidence BETWEEN 0 AND 1", name="ck_cons_conf_range"),
        Index("ix_cons_fac_med_period", "facility_id", "medicine_id", "period_end"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    facility_id: Mapped[str] = mapped_column(ForeignKey("facility.id"))
    medicine_id: Mapped[str] = mapped_column(ForeignKey("medicine.id"))
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    quantity: Mapped[int] = mapped_column(BigInteger)


class CommitmentRow(Base):
    __tablename__ = "commitment"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_commitment_qty_pos"),
        Index("ix_commitment_node_med", "node_id", "medicine_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    node_id: Mapped[str] = mapped_column(ForeignKey("facility.id"))
    medicine_id: Mapped[str] = mapped_column(ForeignKey("medicine.id"))
    quantity: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(Text)
    until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProcurementOrderRow(_ProvenanceMixin, Base):
    __tablename__ = "procurement_order"
    __table_args__ = (
        CheckConstraint("qty_ordered > 0", name="ck_order_qty_pos"),
        CheckConstraint(
            "qty_received >= 0 AND qty_received <= qty_ordered", name="ck_order_received_range"
        ),
        CheckConstraint("expected_at >= ordered_at", name="ck_order_expected_after_ordered"),
        CheckConstraint("prov_confidence BETWEEN 0 AND 1", name="ck_order_conf_range"),
        Index("ix_order_node_med", "to_node_id", "medicine_id"),
    )

    order_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    medicine_id: Mapped[str] = mapped_column(ForeignKey("medicine.id"))
    to_node_id: Mapped[str] = mapped_column(ForeignKey("facility.id"))
    from_node_id: Mapped[str | None] = mapped_column(ForeignKey("facility.id"), nullable=True)
    qty_ordered: Mapped[int] = mapped_column(BigInteger)
    qty_received: Mapped[int] = mapped_column(BigInteger, default=0)
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[OrderStatus] = mapped_column(_enum(OrderStatus, "order_status"))
