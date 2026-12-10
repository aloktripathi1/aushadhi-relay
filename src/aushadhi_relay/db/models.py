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
    Boolean,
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
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from aushadhi_relay.cases.machine import HUMAN_ONLY_ACTIONS
from aushadhi_relay.cases.model import TERMINAL_STATES, Action, ActorKind, CaseState
from aushadhi_relay.chat.model import MessageStatus
from aushadhi_relay.domain.enums import (
    Criticality,
    FacilityType,
    OrderStatus,
    ProvenanceKind,
    Role,
    StockStatus,
    Urgency,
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


def _sql_list(values: list[str]) -> str:
    return ", ".join(f"'{v}'" for v in sorted(values))


HUMAN_ONLY_SQL = _sql_list([a.value for a in HUMAN_ONLY_ACTIONS])
TERMINAL_SQL = _sql_list([s.value for s in TERMINAL_STATES])


class ShortageCaseRow(Base):
    """Projection of a case's current state. The events are the truth; this row is a cache."""

    __tablename__ = "shortage_case"
    __table_args__ = (
        CheckConstraint("seq >= 1", name="ck_case_seq_pos"),
        CheckConstraint("need_qty >= 0", name="ck_case_need_nonneg"),
        Index("ix_case_state", "state"),
        # At most one live case per (facility, medicine): no duplicate work on one shortage.
        Index(
            "uq_case_one_live_per_shortage",
            "recipient_id",
            "medicine_id",
            unique=True,
            postgresql_where=text(f"state NOT IN ({TERMINAL_SQL})"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    recipient_id: Mapped[str] = mapped_column(ForeignKey("facility.id"))
    medicine_id: Mapped[str] = mapped_column(ForeignKey("medicine.id"))
    state: Mapped[CaseState] = mapped_column(_enum(CaseState, "case_state"))
    urgency: Mapped[Urgency | None] = mapped_column(_enum(Urgency, "urgency"), nullable=True)
    seq: Mapped[int] = mapped_column(Integer)
    need_qty: Mapped[int] = mapped_column(BigInteger, default=0)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    snapshot: Mapped[dict[str, object]] = mapped_column(JSONB)


class CaseEventRow(Base):
    """Append-only (a trigger rejects UPDATE and DELETE). Primary key (case, seq)."""

    __tablename__ = "case_event"
    __table_args__ = (
        CheckConstraint("seq >= 1", name="ck_event_seq_pos"),
        CheckConstraint("(seq = 1) = (from_state IS NULL)", name="ck_event_first_has_no_from"),
        CheckConstraint(
            "actor_role IS NULL OR actor_kind = 'human'", name="ck_event_only_humans_hold_roles"
        ),
        # D-032, third layer: a decision recorded by anything but a human is impossible.
        CheckConstraint(
            f"action NOT IN ({HUMAN_ONLY_SQL}) OR actor_kind = 'human'",
            name="ck_event_decisions_are_human",
        ),
        CheckConstraint(
            "action <> 'approve' OR actor_role IS NOT NULL", name="ck_event_approval_has_role"
        ),
    )

    case_id: Mapped[str] = mapped_column(ForeignKey("shortage_case.id"), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    action: Mapped[Action] = mapped_column(_enum(Action, "case_action"))
    actor_kind: Mapped[ActorKind] = mapped_column(_enum(ActorKind, "actor_kind"))
    actor_id: Mapped[str] = mapped_column(String(64))
    actor_role: Mapped[Role | None] = mapped_column(_enum(Role, "role"), nullable=True)
    actor_facility_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    from_state: Mapped[CaseState | None] = mapped_column(
        _enum(CaseState, "case_from_state"), nullable=True
    )
    to_state: Mapped[CaseState] = mapped_column(_enum(CaseState, "case_to_state"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    evidence_refs: Mapped[list[str]] = mapped_column(JSONB, default=list)
    rule_version: Mapped[str] = mapped_column(Text, default="")


class ChatMessageRow(Base):
    """A Field Chat message. Reply fields are filled once, by the person who answers."""

    __tablename__ = "chat_message"
    __table_args__ = (
        Index("ix_chat_to", "to_role", "to_facility_id", "status"),
        Index("ix_chat_case", "case_id"),
        CheckConstraint(
            "(status = 'answered') = (answered_by IS NOT NULL)",
            name="ck_chat_answer_matches_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("shortage_case.id"))
    to_role: Mapped[Role] = mapped_column(_enum(Role, "chat_to_role"))
    to_facility_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    template_id: Mapped[str] = mapped_column(String(64))
    text_en: Mapped[str] = mapped_column(Text)
    text_hi: Mapped[str] = mapped_column(Text)
    choices: Mapped[list[dict[str, object]]] = mapped_column(JSONB, default=list)
    state_at_send: Mapped[CaseState] = mapped_column(_enum(CaseState, "chat_state_at_send"))
    status: Mapped[MessageStatus] = mapped_column(_enum(MessageStatus, "message_status"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    answered_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    answer_choice: Mapped[str | None] = mapped_column(String(64), nullable=True)
    answer_quantity: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class LlmCallRow(Base):
    """Every model call, live or replayed (NFR-AUD-02). Live spend is the sum of live costs."""

    __tablename__ = "llm_call"
    __table_args__ = (
        CheckConstraint("cost_usd >= 0", name="ck_llm_cost_nonneg"),
        CheckConstraint("NOT cached OR cost_usd = 0", name="ck_llm_replay_is_free"),
        Index("ix_llm_case", "case_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    case_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agent: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    request: Mapped[dict[str, object]] = mapped_column(JSONB)
    response: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer)
    completion_tokens: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[float] = mapped_column(Float)
    cached: Mapped[bool] = mapped_column(Boolean)
    ok: Mapped[bool] = mapped_column(Boolean)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FieldNoteRow(_ProvenanceMixin, Base):
    """Free text from staff. Untrusted: stored verbatim, never interpreted as a command."""

    __tablename__ = "field_note"
    __table_args__ = (
        CheckConstraint("prov_confidence BETWEEN 0 AND 1", name="ck_note_conf_range"),
        Index("ix_note_fac_med", "facility_id", "medicine_id"),
    )

    note_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    facility_id: Mapped[str] = mapped_column(ForeignKey("facility.id"))
    medicine_id: Mapped[str | None] = mapped_column(ForeignKey("medicine.id"), nullable=True)
    written_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    author: Mapped[str] = mapped_column(String(120))
    text: Mapped[str] = mapped_column(Text)


class AccessGrantRow(Base):
    """Who may sign in with Google and in which role (D-051). No row means no access.

    There is deliberately no foreign key to `facility`: the facility list is reloaded on
    development databases and must never take the allow-list with it.
    """

    __tablename__ = "access_grant"
    __table_args__ = (
        CheckConstraint(
            "role IN ('facility_incharge', 'chc_medical_officer', 'store_manager', "
            "'district_officer')",
            name="ck_grant_role",
        ),
        CheckConstraint("email = lower(email) AND email LIKE '%_@_%'", name="ck_grant_email"),
        Index("ux_grant_email", "email", unique=True),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(320))
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(32))
    facility_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_by: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str] = mapped_column(String(320))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
