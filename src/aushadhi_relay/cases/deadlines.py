"""Who is a case waiting on, and until when? A pure function of the case, its events and policy.

A case that needs a person always has an answer here: a named role and a deadline. Past the
deadline the watchdog (`CaseService.sweep`) reminds that role and then alerts the district
officer. Nothing in this module, or in the sweep, ever decides on a person's behalf (D-048).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from aushadhi_relay.cases.model import Action, Case, CaseEvent, CaseState
from aushadhi_relay.domain import Role, Urgency
from aushadhi_relay.policy import Policy

MAX_LEVEL = 3  # reminder, alert to the district officer, then a last "still waiting" alert


class Scope(StrEnum):
    RECIPIENT = "recipient"  # the facility that needs the stock
    SOURCE = "source"  # the facility (or facilities) asked to give it
    APPROVER = "approver"  # whoever the approver rule names
    DISTRICT = "district"  # the district officer


class WaitKind(StrEnum):
    VERIFICATION = "verification"
    APPROVAL = "approval"
    DISPATCH = "dispatch"
    DEPARTURE = "departure"
    RECEIPT = "receipt"
    ESCALATION = "escalation_review"
    DISCREPANCY = "discrepancy_review"  # an unmatched receipt waits for the officer (D-055)


@dataclass(frozen=True)
class Deadline:
    kind: WaitKind
    state: CaseState
    since: datetime  # when the case began waiting
    due_at: datetime
    scope: Scope
    role: Role | None  # the named role when the case itself knows it (approver, officer)
    what: str  # plain English: what the case is waiting for

    def overdue(self, now: datetime) -> bool:
        return now > self.due_at

    def level(self, now: datetime, policy: Policy) -> int:
        """0 while on time; 1 at the deadline; one more per reminder interval, to MAX_LEVEL."""
        if now <= self.due_at:
            return 0
        step = timedelta(hours=policy.service_levels.reminder_interval_hours)
        return min(MAX_LEVEL, 1 + int((now - self.due_at) / step))


def entered_at(events: Sequence[CaseEvent]) -> CaseEvent:
    """The latest event that moved the case into its current state (commentary does not)."""
    for e in reversed(events):
        if e.action is not Action.ANNOTATE:
            return e
    raise ValueError("a case has no events")  # pragma: no cover


def deadline_for(case: Case, events: Sequence[CaseEvent], policy: Policy) -> Deadline | None:
    """The deadline of the step a person must take, or None if the system moves the case."""
    sl = policy.service_levels
    urgency = case.urgency or Urgency.MEDIUM  # unknown urgency is treated as middling
    since = entered_at(events).at

    def due(
        kind: WaitKind, hours: float, scope: Scope, what: str, role: Role | None = None
    ) -> Deadline:
        return Deadline(kind, case.state, since, since + timedelta(hours=hours), scope, role, what)

    match case.state:
        case CaseState.NEEDS_VERIFICATION:
            return due(
                WaitKind.VERIFICATION,
                sl.verification_hours,
                Scope.RECIPIENT,
                "the facility to count its shelf and confirm the shortage",
            )
        case CaseState.AWAITING_APPROVAL:
            return due(
                WaitKind.APPROVAL,
                sl.approval_hours[urgency],
                Scope.APPROVER,
                "an approver to decide on the plan",
                case.required_approver,
            )
        case CaseState.APPROVED:
            return due(
                WaitKind.DISPATCH,
                sl.dispatch_hours[urgency],
                Scope.SOURCE,
                "the source to hand the stock over for dispatch",
            )
        case CaseState.DISPATCHED:
            return due(
                WaitKind.DEPARTURE,
                sl.departure_hours,
                Scope.SOURCE,
                "the source to confirm the vehicle has left",
            )
        case CaseState.IN_TRANSIT:
            eta = case.eta or since
            return Deadline(
                WaitKind.RECEIPT,
                case.state,
                since,
                eta + timedelta(hours=sl.receipt_grace_hours),
                Scope.RECIPIENT,
                None,
                "the recipient to confirm what arrived (the load is past its ETA)",
            )
        case CaseState.ESCALATED:
            return due(
                WaitKind.ESCALATION,
                sl.escalation_review_hours,
                Scope.DISTRICT,
                "the district officer to decide the next step",
                Role.DISTRICT_OFFICER,
            )
        case CaseState.RECONCILED if case.held_for_discrepancy:
            return due(
                WaitKind.DISCREPANCY,
                sl.escalation_review_hours,
                Scope.DISTRICT,
                "the district officer to accept or reject a receipt that did not match the plan",
                Role.DISTRICT_OFFICER,
            )
    return None


def reminders_sent(events: Sequence[CaseEvent], since_seq: int) -> int:
    """The highest reminder level already recorded since the case entered its current state."""
    return max(
        (
            int(e.payload.get("level", 0))
            for e in events
            if e.action is Action.ANNOTATE
            and e.seq > since_seq
            and e.payload.get("kind") == "overdue"
        ),
        default=0,
    )
