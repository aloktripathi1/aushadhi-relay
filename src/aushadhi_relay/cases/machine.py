"""The case state machine: a pure transition table plus `decide`, `apply` and `replay`.

Nothing here touches a database, the clock or a language model. `decide` is the single gate
every action passes through, whoever (or whatever) asks for it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from aushadhi_relay.cases.model import (
    TERMINAL_STATES,
    Action,
    Actor,
    ActorKind,
    Case,
    CaseEvent,
    CaseState,
)
from aushadhi_relay.domain import Role, Urgency

S, A, K = CaseState, Action, ActorKind
HUMAN = frozenset({K.HUMAN})
AUTO = frozenset({K.SYSTEM, K.AGENT})  # machine actors: may propose and advance, never decide
SYS = frozenset({K.SYSTEM})
ANY = frozenset({K.HUMAN, K.SYSTEM, K.AGENT})


class TransitionError(Exception):
    """Base class for every refusal."""


class IllegalTransition(TransitionError):
    pass


class NotAuthorised(TransitionError):
    pass


class GuardFailed(TransitionError):
    pass


Guard = Callable[[Case, Mapping[str, Any], Actor], None]  # raises GuardFailed
RoleSet = Callable[[Case], frozenset[Role]]


@dataclass(frozen=True)
class Rule:
    to: CaseState
    kinds: frozenset[ActorKind]
    roles: RoleSet | None = None  # for HUMAN actors: who may do it (None = no role needed)
    scope: str | None = None  # "source" | "recipient": the human's facility must match
    guard: Guard | None = None
    needs_reason: bool = False


# ------------------------------------------------------------------ role sets
OFFICER = Role.DISTRICT_OFFICER
SOURCE_ROLES = frozenset({Role.CHC_MEDICAL_OFFICER, Role.STORE_MANAGER, OFFICER})
RECIPIENT_ROLES = frozenset({Role.FACILITY_INCHARGE, OFFICER})


def _approvers(case: Case) -> frozenset[Role]:
    needed = case.required_approver
    return frozenset({OFFICER}) if needed is None else frozenset({needed, OFFICER})


def _fixed(roles: frozenset[Role]) -> RoleSet:
    return lambda _case: roles


# ------------------------------------------------------------------ guards
def _need(payload: Mapping[str, Any], key: str, kind: type) -> Any:
    value = payload.get(key)
    if not isinstance(value, kind) or isinstance(value, bool):
        raise GuardFailed(f"payload field '{key}' must be {kind.__name__}")
    return value


def _guard_submit_plan(case: Case, p: Mapping[str, Any], actor: Actor) -> None:
    _need(p, "option_id", str)
    if _need(p, "total_qty", int) <= 0:
        raise GuardFailed("a plan must move a positive quantity")
    sources = p.get("source_ids")
    if not isinstance(sources, list | tuple) or not sources:
        raise GuardFailed("a plan must name its sources")
    violations = p.get("verifier_violations")
    if violations != []:
        raise GuardFailed("only a plan with a clean independent verification can be submitted")
    _need(p, "required_approver", str)
    _need(p, "approver_rule_id", str)


def _guard_dispatch(case: Case, p: Mapping[str, Any], actor: Actor) -> None:
    """Dispatch details are optional here (the service fills defaults) but never malformed."""
    eta = p.get("eta")
    if eta is not None:
        try:
            parsed = datetime.fromisoformat(str(eta))
        except ValueError as exc:
            raise GuardFailed("eta must be an ISO date and time") from exc
        if parsed.tzinfo is None:
            raise GuardFailed("eta must carry a time zone")
    vehicle = p.get("vehicle")
    if vehicle is not None and (not isinstance(vehicle, str) or len(vehicle) > 80):
        raise GuardFailed("vehicle must be short text")
    qty = p.get("dispatched_qty")
    if qty is not None and (not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0):
        raise GuardFailed("dispatched_qty must be a positive whole number")


def _guard_receipt(case: Case, p: Mapping[str, Any], actor: Actor) -> None:
    lines = p.get("lines")
    if not isinstance(lines, list) or not lines:
        raise GuardFailed("a receipt needs at least one line")
    total = 0
    for line in lines:
        qty = line.get("quantity") if isinstance(line, dict) else None
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 0:
            raise GuardFailed("receipt quantities must be non-negative integers")
        total += qty
    if p.get("received_qty") != total:
        raise GuardFailed("received_qty must equal the sum of the receipt lines")


def _guard_reconcile(case: Case, p: Mapping[str, Any], actor: Actor) -> None:
    if case.received_qty is None:
        raise GuardFailed("nothing has been received yet")


def _guard_resolve(case: Case, p: Mapping[str, Any], actor: Actor) -> None:
    if case.received_qty is None or case.received_qty < case.plan_qty:
        raise GuardFailed("a case is resolved only when what was received covers the approved plan")
    if case.reconcile_status != "matched":
        # The system never decides that a discrepancy is acceptable (D-055).
        raise GuardFailed("the receipt did not match the plan: a person must accept or reject it")


def _guard_held(case: Case, p: Mapping[str, Any], actor: Actor) -> None:
    if not case.held_for_discrepancy:
        raise GuardFailed("there is no unmatched receipt waiting for a decision")


def _guard_short(case: Case, p: Mapping[str, Any], actor: Actor) -> None:
    if case.received_qty is None or case.received_qty >= case.plan_qty:
        raise GuardFailed("receipt was not short")


def _guard_annotate(case: Case, p: Mapping[str, Any], actor: Actor) -> None:
    _need(p, "kind", str)


# ------------------------------------------------------------------ the table
TRANSITIONS: dict[tuple[CaseState, Action], Rule] = {
    (S.DETECTED, A.FLAG_FOR_VERIFICATION): Rule(S.NEEDS_VERIFICATION, AUTO),
    (S.DETECTED, A.CONFIRM_SHORTAGE): Rule(S.TRIAGED, AUTO),
    (S.NEEDS_VERIFICATION, A.FACILITY_CONFIRMS): Rule(
        S.TRIAGED, HUMAN, _fixed(RECIPIENT_ROLES), scope="recipient"
    ),
    (S.NEEDS_VERIFICATION, A.FACILITY_REFUTES): Rule(
        S.CLOSED_NOT_A_SHORTAGE,
        HUMAN,
        _fixed(RECIPIENT_ROLES),
        scope="recipient",
        needs_reason=True,
    ),
    (S.TRIAGED, A.BEGIN_INVESTIGATION): Rule(S.INVESTIGATING, AUTO),
    (S.INVESTIGATING, A.RECORD_FINDINGS): Rule(S.SOURCING, AUTO),
    (S.SOURCING, A.SOURCES_FOUND): Rule(S.PLANNING, AUTO),
    (S.SOURCING, A.NO_FEASIBLE_SOURCE): Rule(S.ESCALATED, AUTO),
    (S.PLANNING, A.SUBMIT_PLAN): Rule(S.AWAITING_APPROVAL, AUTO, guard=_guard_submit_plan),
    # --- the human gate
    (S.AWAITING_APPROVAL, A.APPROVE): Rule(S.APPROVED, HUMAN, _approvers),
    (S.AWAITING_APPROVAL, A.REJECT): Rule(S.REPLANNING, HUMAN, _approvers, needs_reason=True),
    (S.AWAITING_APPROVAL, A.MODIFY): Rule(S.REPLANNING, HUMAN, _approvers, needs_reason=True),
    (S.AWAITING_APPROVAL, A.REQUEST_INFO): Rule(S.REPLANNING, HUMAN, _approvers, needs_reason=True),
    (S.REPLANNING, A.REPLAN): Rule(S.PLANNING, AUTO),
    (S.REPLANNING, A.OPTIONS_EXHAUSTED): Rule(S.ESCALATED, AUTO),
    # --- execution
    (S.APPROVED, A.CONFIRM_DISPATCH): Rule(
        S.DISPATCHED, HUMAN, _fixed(SOURCE_ROLES), scope="source", guard=_guard_dispatch
    ),
    (S.APPROVED, A.TRANSPORT_UNAVAILABLE): Rule(
        S.REPLANNING, HUMAN, _fixed(SOURCE_ROLES), scope="source", needs_reason=True
    ),
    (S.DISPATCHED, A.TRANSPORT_UNAVAILABLE): Rule(
        S.REPLANNING, HUMAN, _fixed(SOURCE_ROLES), scope="source", needs_reason=True
    ),
    (S.APPROVED, A.SOURCE_STOCK_INVALID): Rule(
        S.REPLANNING,
        frozenset({K.HUMAN, K.SYSTEM}),
        _fixed(SOURCE_ROLES),
        scope="source",
        needs_reason=True,
    ),
    (S.DISPATCHED, A.MARK_IN_TRANSIT): Rule(
        S.IN_TRANSIT, frozenset({K.HUMAN, K.SYSTEM}), _fixed(SOURCE_ROLES), scope="source"
    ),
    (S.IN_TRANSIT, A.TRANSIT_FAILED): Rule(
        S.REPLANNING,
        frozenset({K.HUMAN, K.SYSTEM}),
        _fixed(SOURCE_ROLES | RECIPIENT_ROLES),
        needs_reason=True,
    ),
    (S.IN_TRANSIT, A.CONFIRM_RECEIPT): Rule(
        S.RECEIVED, HUMAN, _fixed(RECIPIENT_ROLES), scope="recipient", guard=_guard_receipt
    ),
    (S.RECEIVED, A.RECONCILE): Rule(S.RECONCILED, SYS, guard=_guard_reconcile),
    (S.RECONCILED, A.RESOLVE): Rule(S.RESOLVED, SYS, guard=_guard_resolve),
    (S.RECONCILED, A.RECEIPT_SHORT): Rule(S.REPLANNING, SYS, guard=_guard_short),
    # An unmatched receipt (wrong batch or more than planned) waits for the officer (D-055).
    (S.RECONCILED, A.ACCEPT_DISCREPANCY): Rule(
        S.RESOLVED, HUMAN, _fixed(frozenset({OFFICER})), needs_reason=True, guard=_guard_held
    ),
    (S.RECONCILED, A.REJECT_RECEIPT): Rule(
        S.REPLANNING, HUMAN, _fixed(frozenset({OFFICER})), needs_reason=True, guard=_guard_held
    ),
    # --- exceptions
    # The officer or the watchdog may look again when evidence changes (D-048). The service
    # refuses it unless a verified, untried option exists; the plan still goes to a human.
    (S.PLANNING, A.OPTIONS_EXHAUSTED): Rule(S.ESCALATED, AUTO),
    (S.ESCALATED, A.NEW_OPTION): Rule(
        S.PLANNING, frozenset({K.HUMAN, K.SYSTEM, K.AGENT}), _fixed(frozenset({OFFICER}))
    ),
    (S.ESCALATED, A.AUTHORISE_CLOSURE): Rule(
        S.CLOSED_UNRESOLVED, HUMAN, _fixed(frozenset({OFFICER})), needs_reason=True
    ),
}

# Commentary can be attached in any live state (agent findings, drafted briefings). It is a
# self-loop that `apply` folds as a no-op: it can never move a case or change a plan.
for _state in CaseState:
    if _state not in TERMINAL_STATES:
        TRANSITIONS[(_state, A.ANNOTATE)] = Rule(_state, AUTO, guard=_guard_annotate)

# Actions that only a human can ever perform: the heart of D-003 / D-032.
HUMAN_ONLY_ACTIONS: frozenset[Action] = frozenset(
    {a for (_, a), r in TRANSITIONS.items() if r.kinds == HUMAN}
)


def _authorise(case: Case, action: Action, rule: Rule, actor: Actor) -> None:
    """Who may do this? Raises NotAuthorised. Pure: depends only on the case and the actor."""
    if actor.kind not in rule.kinds:
        raise NotAuthorised(f"a {actor.kind.value} actor cannot perform '{action.value}'")
    if actor.kind is ActorKind.HUMAN and rule.roles is not None:
        allowed = rule.roles(case)
        if actor.role not in allowed:
            raise NotAuthorised(
                f"role {actor.role.value if actor.role else 'none'} cannot perform "
                f"'{action.value}' (needs one of {sorted(r.value for r in allowed)})"
            )
        if actor.role is not OFFICER and rule.scope is not None:
            want = (case.recipient_id,) if rule.scope == "recipient" else case.source_ids
            if actor.facility_id not in want:
                raise NotAuthorised(
                    f"{actor.id} works at {actor.facility_id}, not at the {rule.scope} facility"
                )


def available_actions(case: Case, actor: Actor) -> list[Action]:
    """Actions `actor` could attempt now (guards such as payload checks are not evaluated)."""
    out: list[Action] = []
    for (state, action), rule in TRANSITIONS.items():
        if state is not case.state:
            continue
        try:
            _authorise(case, action, rule, actor)
        except NotAuthorised:
            continue
        out.append(action)
    return out


def decide(
    case: Case,
    action: Action,
    actor: Actor,
    at: datetime,
    *,
    reason: str = "",
    payload: Mapping[str, Any] | None = None,
    evidence_refs: Sequence[str] = (),
    rule_version: str = "",
) -> CaseEvent:
    """Validate an action against the case and return the event that records it."""
    payload = dict(payload or {})
    rule = TRANSITIONS.get((case.state, action))
    if rule is None:
        raise IllegalTransition(
            f"'{action.value}' is not allowed while the case is {case.state.value}"
        )
    _authorise(case, action, rule, actor)
    if rule.needs_reason and not reason.strip():
        raise GuardFailed(f"'{action.value}' requires a reason")
    if rule.guard is not None:
        rule.guard(case, payload, actor)
    return CaseEvent(
        case_id=case.case_id,
        seq=case.seq + 1,
        action=action,
        actor=actor,
        from_state=case.state,
        to_state=rule.to,
        at=at,
        reason=reason,
        payload=payload,
        evidence_refs=tuple(evidence_refs),
        rule_version=rule_version,
    )


def open_event(
    case_id: str,
    recipient_id: str,
    medicine_id: str,
    at: datetime,
    *,
    urgency: Urgency | None,
    need_qty: int,
    actor: Actor,
    rule_version: str,
    evidence_refs: Sequence[str] = (),
) -> CaseEvent:
    return CaseEvent(
        case_id=case_id,
        seq=1,
        action=Action.OPEN,
        actor=actor,
        from_state=None,
        to_state=CaseState.DETECTED,
        at=at,
        reason="shortage reported or detected",
        payload={
            "recipient_id": recipient_id,
            "medicine_id": medicine_id,
            "urgency": urgency.value if urgency else None,
            "need_qty": need_qty,
        },
        evidence_refs=tuple(evidence_refs),
        rule_version=rule_version,
    )


def _cleared() -> dict[str, Any]:
    """Fields that belong to one attempt: wiped when the case returns to planning."""
    return {
        "plan_option_id": None,
        "plan_qty": 0,
        "approved_by": None,
        "received_qty": None,
        "reconcile_status": None,
        "dispatched_qty": None,
        "vehicle": None,
        "eta": None,
    }


def apply(case: Case | None, event: CaseEvent) -> Case:
    """Fold one event into the case. Pure; trusts nothing about the event's consistency."""
    if event.action is Action.OPEN:
        if case is not None or event.seq != 1 or event.from_state is not None:
            raise IllegalTransition("a case can be opened exactly once, as event 1")
        p = event.payload
        urgency = p.get("urgency")
        return Case(
            case_id=event.case_id,
            recipient_id=p["recipient_id"],
            medicine_id=p["medicine_id"],
            state=CaseState.DETECTED,
            seq=1,
            urgency=Urgency(urgency) if urgency else None,
            need_qty=int(p.get("need_qty", 0)),
            opened_at=event.at,
            updated_at=event.at,
        )
    if case is None:
        raise IllegalTransition("the first event of a case must be 'open'")
    if event.case_id != case.case_id or event.seq != case.seq + 1:
        raise IllegalTransition(f"event {event.seq} does not follow {case.seq}: history has a gap")
    rule = TRANSITIONS.get((case.state, event.action))
    if rule is None or event.from_state is not case.state or event.to_state is not rule.to:
        raise IllegalTransition(
            f"event {event.seq} ({event.action.value}) is inconsistent with "
            f"state {case.state.value}"
        )
    changes: dict[str, Any] = {"state": event.to_state, "seq": event.seq, "updated_at": event.at}
    p = event.payload
    if event.action in (Action.SUBMIT_PLAN,):
        changes.update(
            plan_option_id=p["option_id"],
            plan_qty=p["total_qty"],
            source_ids=tuple(p["source_ids"]),
            required_approver=Role(p["required_approver"]),
            approver_rule_id=p["approver_rule_id"],
            approved_by=None,
            received_qty=None,
        )
    elif event.action is Action.APPROVE:
        changes["approved_by"] = event.actor.id
    elif event.action is Action.CONFIRM_DISPATCH:
        eta = p.get("eta")
        changes.update(
            dispatched_qty=p.get("dispatched_qty"),
            vehicle=p.get("vehicle"),
            eta=datetime.fromisoformat(str(eta)) if eta else None,
        )
    elif event.action is Action.RECEIPT_SHORT:
        changes.update(**_cleared(), credited_qty=case.credited_qty + (case.received_qty or 0))
    elif event.action is Action.CONFIRM_RECEIPT:
        changes["received_qty"] = p["received_qty"]
        changes["reconcile_status"] = None
    elif event.action is Action.RECONCILE:
        changes["reconcile_status"] = p.get("status")
    elif event.action in (Action.REPLAN, Action.NEW_OPTION, Action.REJECT_RECEIPT):
        changes.update(**_cleared())
    return case.model_copy(update=changes)


def replay(events: Sequence[CaseEvent]) -> Case:
    """Rebuild a case from its events alone (NFR-AUD-01). Raises on any inconsistency."""
    if not events:
        raise IllegalTransition("a case has no events")
    case: Case | None = None
    for event in events:
        case = apply(case, event)
    assert case is not None
    return case
