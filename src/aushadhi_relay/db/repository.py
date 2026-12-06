"""Repository: the only place that translates between domain objects and table rows.

Everything above this layer works with immutable domain models and never sees SQLAlchemy.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, datetime

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from aushadhi_relay.db.models import (
    CommitmentRow,
    ConsumptionRow,
    FacilityRow,
    FieldNoteRow,
    MedicineRow,
    ProcurementOrderRow,
    StockSnapshotRow,
)
from aushadhi_relay.domain import (
    Commitment,
    ConsumptionRecord,
    Facility,
    FacilityType,
    FieldNote,
    Medicine,
    ProcurementRecord,
    Provenance,
    StockBatch,
)


class InventoryRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    # ------------------------------------------------------------------ writes
    def add_facilities(self, items: Iterable[Facility]) -> None:
        # Parents must exist before children (FK), so insert top-down and flush per level.
        pending = list(items)
        known = set(self._s.scalars(select(FacilityRow.id)))
        while pending:
            ready = [f for f in pending if f.parent_id is None or f.parent_id in known]
            if not ready:
                missing = sorted({f.parent_id for f in pending if f.parent_id})
                raise ValueError(f"facilities reference unknown parents: {missing}")
            self._s.add_all(FacilityRow(**f.model_dump()) for f in ready)
            self._s.flush()
            known.update(f.id for f in ready)
            pending = [f for f in pending if f not in ready]

    def add_medicines(self, items: Iterable[Medicine]) -> None:
        self._s.add_all(
            MedicineRow(
                **{
                    **m.model_dump(exclude={"edl_tiers"}),
                    "edl_tiers": sorted(t.value for t in m.edl_tiers),
                }
            )
            for m in items
        )
        self._s.flush()

    def add_stock(self, items: Iterable[StockBatch]) -> None:
        self._s.add_all(
            StockSnapshotRow(
                **b.model_dump(exclude={"provenance"}),
                prov_source=b.provenance.source,
                prov_kind=b.provenance.kind,
                prov_as_of=b.provenance.as_of,
                prov_confidence=b.provenance.confidence,
            )
            for b in items
        )
        self._s.flush()

    def add_consumption(self, items: Iterable[ConsumptionRecord]) -> None:
        self._s.add_all(
            ConsumptionRow(
                **r.model_dump(exclude={"provenance"}),
                prov_source=r.provenance.source,
                prov_kind=r.provenance.kind,
                prov_as_of=r.provenance.as_of,
                prov_confidence=r.provenance.confidence,
            )
            for r in items
        )
        self._s.flush()

    def add_commitments(self, items: Iterable[Commitment]) -> None:
        self._s.add_all(CommitmentRow(**c.model_dump()) for c in items)
        self._s.flush()

    def add_procurement(self, items: Iterable[ProcurementRecord]) -> None:
        self._s.add_all(
            ProcurementOrderRow(
                **r.model_dump(exclude={"provenance"}),
                prov_source=r.provenance.source,
                prov_kind=r.provenance.kind,
                prov_as_of=r.provenance.as_of,
                prov_confidence=r.provenance.confidence,
            )
            for r in items
        )
        self._s.flush()

    def add_notes(self, items: Iterable[FieldNote]) -> None:
        self._s.add_all(
            FieldNoteRow(
                **n.model_dump(exclude={"provenance"}),
                prov_source=n.provenance.source,
                prov_kind=n.provenance.kind,
                prov_as_of=n.provenance.as_of,
                prov_confidence=n.provenance.confidence,
            )
            for n in items
        )
        self._s.flush()

    # ------------------------------------------------------------------- reads
    def get_facility(self, facility_id: str) -> Facility | None:
        row = self._s.get(FacilityRow, facility_id)
        return _facility(row) if row else None

    def list_facilities(self, type: FacilityType | None = None) -> list[Facility]:
        stmt = select(FacilityRow).order_by(FacilityRow.id)
        if type is not None:
            stmt = stmt.where(FacilityRow.type == type)
        return [_facility(r) for r in self._s.scalars(stmt)]

    def get_medicine(self, medicine_id: str) -> Medicine | None:
        row = self._s.get(MedicineRow, medicine_id)
        return _medicine(row) if row else None

    def list_medicines(self) -> list[Medicine]:
        rows = self._s.scalars(select(MedicineRow).order_by(MedicineRow.id))
        return [_medicine(r) for r in rows]

    def current_stock(
        self,
        facility_id: str | None = None,
        medicine_id: str | None = None,
        *,
        known_at: datetime | None = None,
    ) -> list[StockBatch]:
        """Latest reading of each batch, optionally as it was known at `known_at`.

        `known_at` lets simulations and tests ask "what did we believe at that time?" without
        reading the wall clock.
        """
        stmt = (
            select(StockSnapshotRow)
            .ext(
                distinct_on(
                    StockSnapshotRow.facility_id,
                    StockSnapshotRow.medicine_id,
                    StockSnapshotRow.batch_no,
                )
            )
            .order_by(
                StockSnapshotRow.facility_id,
                StockSnapshotRow.medicine_id,
                StockSnapshotRow.batch_no,
                StockSnapshotRow.prov_as_of.desc(),
            )
        )
        if facility_id is not None:
            stmt = stmt.where(StockSnapshotRow.facility_id == facility_id)
        if medicine_id is not None:
            stmt = stmt.where(StockSnapshotRow.medicine_id == medicine_id)
        if known_at is not None:
            stmt = stmt.where(StockSnapshotRow.prov_as_of <= known_at)
        return [_stock(r) for r in self._s.scalars(stmt)]

    def stock_history(self, facility_id: str, medicine_id: str, batch_no: str) -> list[StockBatch]:
        """Every reading of one batch, oldest first (used for reconciliation)."""
        stmt = (
            select(StockSnapshotRow)
            .where(
                StockSnapshotRow.facility_id == facility_id,
                StockSnapshotRow.medicine_id == medicine_id,
                StockSnapshotRow.batch_no == batch_no,
            )
            .order_by(StockSnapshotRow.prov_as_of)
        )
        return [_stock(r) for r in self._s.scalars(stmt)]

    def consumption(
        self, facility_id: str, medicine_id: str, *, since: date | None = None
    ) -> list[ConsumptionRecord]:
        """Records for a facility/medicine whose period ends on or after `since`."""
        stmt = (
            select(ConsumptionRow)
            .where(
                ConsumptionRow.facility_id == facility_id,
                ConsumptionRow.medicine_id == medicine_id,
            )
            .order_by(ConsumptionRow.period_start)
        )
        if since is not None:
            stmt = stmt.where(ConsumptionRow.period_end >= since)
        return [_consumption(r) for r in self._s.scalars(stmt)]

    def procurement(self, to_node_id: str, medicine_id: str) -> list[ProcurementRecord]:
        """Orders into a node for a medicine, oldest first."""
        stmt = (
            select(ProcurementOrderRow)
            .where(
                ProcurementOrderRow.to_node_id == to_node_id,
                ProcurementOrderRow.medicine_id == medicine_id,
            )
            .order_by(ProcurementOrderRow.ordered_at)
        )
        return [_procurement(r) for r in self._s.scalars(stmt)]

    # -- whole-district views for one medicine (everything a case needs to reason about)
    def medicine_consumption(self, medicine_id: str) -> list[ConsumptionRecord]:
        stmt = (
            select(ConsumptionRow)
            .where(ConsumptionRow.medicine_id == medicine_id)
            .order_by(ConsumptionRow.facility_id, ConsumptionRow.period_start)
        )
        return [_consumption(r) for r in self._s.scalars(stmt)]

    def medicine_commitments(self, medicine_id: str) -> list[Commitment]:
        stmt = select(CommitmentRow).where(CommitmentRow.medicine_id == medicine_id)
        return [_commitment(r) for r in self._s.scalars(stmt.order_by(CommitmentRow.id))]

    def medicine_procurement(self, medicine_id: str) -> list[ProcurementRecord]:
        stmt = (
            select(ProcurementOrderRow)
            .where(ProcurementOrderRow.medicine_id == medicine_id)
            .order_by(ProcurementOrderRow.ordered_at, ProcurementOrderRow.order_id)
        )
        return [_procurement(r) for r in self._s.scalars(stmt)]

    def medicine_notes(self, medicine_id: str) -> list[FieldNote]:
        """Notes about this medicine, plus general notes about a facility (medicine unset)."""
        stmt = (
            select(FieldNoteRow)
            .where(or_(FieldNoteRow.medicine_id == medicine_id, FieldNoteRow.medicine_id.is_(None)))
            .order_by(FieldNoteRow.written_at, FieldNoteRow.note_id)
        )
        return [_note(r) for r in self._s.scalars(stmt)]

    def active_commitments(
        self, node_id: str, medicine_id: str, *, at: datetime
    ) -> Sequence[Commitment]:
        stmt = select(CommitmentRow).where(
            CommitmentRow.node_id == node_id,
            CommitmentRow.medicine_id == medicine_id,
            or_(CommitmentRow.until.is_(None), CommitmentRow.until > at),
        )
        return [_commitment(r) for r in self._s.scalars(stmt)]


# ----------------------------------------------------------------- row -> domain
def _facility(r: FacilityRow) -> Facility:
    return Facility(
        id=r.id,
        name=r.name,
        type=r.type,
        district=r.district,
        parent_id=r.parent_id,
        latitude=r.latitude,
        longitude=r.longitude,
    )


def _medicine(r: MedicineRow) -> Medicine:
    return Medicine(
        id=r.id,
        name=r.name,
        form=r.form,
        strength=r.strength,
        pack_size=r.pack_size,
        criticality=r.criticality,
        edl_tiers=frozenset(FacilityType(t) for t in r.edl_tiers),
    )


def _prov(r: StockSnapshotRow | ConsumptionRow | ProcurementOrderRow) -> Provenance:
    return Provenance(
        source=r.prov_source, kind=r.prov_kind, as_of=r.prov_as_of, confidence=r.prov_confidence
    )


def _stock(r: StockSnapshotRow) -> StockBatch:
    return StockBatch(
        facility_id=r.facility_id,
        medicine_id=r.medicine_id,
        batch_no=r.batch_no,
        quantity=r.quantity,
        expiry=r.expiry,
        status=r.status,
        provenance=_prov(r),
    )


def _consumption(r: ConsumptionRow) -> ConsumptionRecord:
    return ConsumptionRecord(
        facility_id=r.facility_id,
        medicine_id=r.medicine_id,
        period_start=r.period_start,
        period_end=r.period_end,
        quantity=r.quantity,
        provenance=_prov(r),
    )


def _note(r: FieldNoteRow) -> FieldNote:
    return FieldNote(
        note_id=r.note_id,
        facility_id=r.facility_id,
        medicine_id=r.medicine_id,
        written_at=r.written_at,
        author=r.author,
        text=r.text,
        provenance=Provenance(
            source=r.prov_source, kind=r.prov_kind, as_of=r.prov_as_of, confidence=r.prov_confidence
        ),
    )


def _commitment(r: CommitmentRow) -> Commitment:
    return Commitment(
        node_id=r.node_id,
        medicine_id=r.medicine_id,
        quantity=r.quantity,
        reason=r.reason,
        until=r.until,
    )


def _procurement(r: ProcurementOrderRow) -> ProcurementRecord:
    return ProcurementRecord(
        order_id=r.order_id,
        medicine_id=r.medicine_id,
        to_node_id=r.to_node_id,
        from_node_id=r.from_node_id,
        qty_ordered=r.qty_ordered,
        qty_received=r.qty_received,
        ordered_at=r.ordered_at,
        expected_at=r.expected_at,
        received_at=r.received_at,
        status=r.status,
        provenance=_prov(r),
    )
