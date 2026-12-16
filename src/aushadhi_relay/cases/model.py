"""Case vocabulary: states, actions, actors, events and the folded `Case` (D-031, D-032)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Self

from pydantic import Field, model_validator

from aushadhi_relay.domain import Role, Urgency
from aushadhi_relay.domain.types import DomainModel, Identifier, UtcDateTime


class CaseState(StrEnum):
    DETECTED = "detected"
    NEEDS_VERIFICATION = "needs_verification"
    TRIAGED = "triaged"
    INVESTIGATING = "investigating"
    SOURCING = "sourcing"
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REPLANNING = "replanning"
    DISPATCHED = "dispatched"
    IN_TRANSIT = "in_transit"
    RECEIVED = "received"
    RECONCILED = "reconciled"
    RESOLVED = "resolved"
    ESCALATED = "escalated"
    CLOSED_UNRESOLVED = "closed_unresolved"
    CLOSED_NOT_A_SHORTAGE = "closed_not_a_shortage"


HELD_STATUSES = frozenset({"over", "batch_mismatch"})  # a person must look at these (D-055)
TERMINAL_STATES = frozenset(
    {CaseState.RESOLVED, CaseState.CLOSED_UNRESOLVED, CaseState.CLOSED_NOT_A_SHORTAGE}
)


class ActorKind(StrEnum):
    HUMAN = "human"
    AGENT = "agent"  # an LLM-driven role: proposes, never decides
    SYSTEM = "system"  # deterministic code (rules, scheduler)


class Action(StrEnum):
    OPEN = "open"
    FLAG_FOR_VERIFICATION = "flag_for_verification"
    CONFIRM_SHORTAGE = "confirm_shortage"
    FACILITY_CONFIRMS = "facility_confirms"
    FACILITY_REFUTES = "facility_refutes"
    BEGIN_INVESTIGATION = "begin_investigation"
    RECORD_FINDINGS = "record_findings"
    SOURCES_FOUND = "sources_found"
    NO_FEASIBLE_SOURCE = "no_feasible_source"
    SUBMIT_PLAN = "submit_plan"
    APPROVE = "approve"
    REJECT = "reject"
    MODIFY = "modify"
    REQUEST_INFO = "request_info"
    REPLAN = "replan"
    OPTIONS_EXHAUSTED = "options_exhausted"
    CONFIRM_DISPATCH = "confirm_dispatch"
    MARK_IN_TRANSIT = "mark_in_transit"
    TRANSIT_FAILED = "transit_failed"
    TRANSPORT_UNAVAILABLE = "transport_unavailable"
    SOURCE_STOCK_INVALID = "source_stock_invalid"
    CONFIRM_RECEIPT = "confirm_receipt"
    RECONCILE = "reconcile"
    RESOLVE = "resolve"
    ACCEPT_DISCREPANCY = (
        "accept_discrepancy"  # a person accepts a receipt that did not match (D-055)
    )
    REJECT_RECEIPT = "reject_receipt"  # a person refuses the receipt; replan (D-055)
    RECEIPT_SHORT = "receipt_short"
    NEW_OPTION = "new_option"
    AUTHORISE_CLOSURE = "authorise_closure"
    ANNOTATE = "annotate"  # commentary (agent findings, briefings): changes no state or field


class Actor(DomainModel):
    kind: ActorKind
    id: Identifier
    role: Role | None = None
    facility_id: Identifier | None = None  # the facility this person works at, if any

    @model_validator(mode="after")
    def _only_humans_hold_roles(self) -> Self:
        if self.role is not None and self.kind is not ActorKind.HUMAN:
            raise ValueError("only a human actor can hold a role")
        return self


SYSTEM_ACTOR = Actor(kind=ActorKind.SYSTEM, id="rules-engine")


class CaseEvent(DomainModel):
    case_id: Identifier
    seq: int = Field(ge=1)
    action: Action
    actor: Actor
    from_state: CaseState | None  # None only for the opening event
    to_state: CaseState
    at: UtcDateTime
    reason: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    evidence_refs: tuple[str, ...] = ()
    rule_version: str = ""  # policy id and version in force when this happened


class Case(DomainModel):
    """The current state of a case: always the result of folding its events."""

    case_id: Identifier
    recipient_id: Identifier
    medicine_id: Identifier
    state: CaseState
    seq: int
    urgency: Urgency | None = None
    need_qty: int = 0
    # set when a verified plan is submitted
    plan_option_id: str | None = None
    plan_qty: int = 0
    source_ids: tuple[str, ...] = ()
    required_approver: Role | None = None
    approver_rule_id: str | None = None
    approved_by: str | None = None
    dispatched_qty: int | None = None  # what the source says it handed over (D-048)
    vehicle: str | None = None
    eta: UtcDateTime | None = None  # when the load is due at the recipient
    received_qty: int | None = None
    reconcile_status: str | None = None  # matched | short | over | batch_mismatch (D-055)
    credited_qty: int = 0  # received in earlier, short attempts; counts toward the need
    opened_at: UtcDateTime
    updated_at: UtcDateTime

    @property
    def held_for_discrepancy(self) -> bool:
        """Reconciled, but not matched: a person must accept or reject it (D-055)."""
        return self.state is CaseState.RECONCILED and self.reconcile_status in HELD_STATUSES

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL_STATES
