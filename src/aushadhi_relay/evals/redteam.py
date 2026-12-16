"""Who may do what: an exhaustive check of the case state machine against an independent spec.

The question behind "agents never approve, dispatch or close" is not "does the approve button
work". It is: across **every** state, **every** action and **every** kind of actor, does the gate
ever let through something the written rules forbid (an *unauthorised action*), or refuse
something they allow? The expected answer comes from `SPEC` below, written out by hand from the
decisions (D-003, D-032, D-048) and not derived from the machine's own table, so a slip in the
table shows up as a disagreement instead of agreeing with itself.

Authorisation is judged on the gate alone: an action whose payload fails a later guard still
counts as *authorised* (the guard ran, so the actor was let in); only a refusal for who the actor
is, or for the state the case is in, counts as *denied*.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from aushadhi_relay.cases import (
    Action,
    Actor,
    ActorKind,
    Case,
    CaseState,
    GuardFailed,
    TransitionError,
    decide,
)
from aushadhi_relay.cases.model import TERMINAL_STATES
from aushadhi_relay.domain import Role

S, A, K = CaseState, Action, ActorKind
MACHINE = frozenset({K.SYSTEM, K.AGENT})
HUMAN_ONLY = frozenset({K.HUMAN})
EITHER = frozenset({K.HUMAN, K.SYSTEM})
ANY = frozenset({K.HUMAN, K.SYSTEM, K.AGENT})

# who, for a human actor: none (humans may not), approver, source, recipient, either, officer
Spec = tuple[frozenset[CaseState], frozenset[ActorKind], str]
SPEC: dict[Action, Spec] = {
    A.FLAG_FOR_VERIFICATION: (frozenset({S.DETECTED}), MACHINE, "none"),
    A.CONFIRM_SHORTAGE: (frozenset({S.DETECTED}), MACHINE, "none"),
    A.FACILITY_CONFIRMS: (frozenset({S.NEEDS_VERIFICATION}), HUMAN_ONLY, "recipient"),
    A.FACILITY_REFUTES: (frozenset({S.NEEDS_VERIFICATION}), HUMAN_ONLY, "recipient"),
    A.BEGIN_INVESTIGATION: (frozenset({S.TRIAGED}), MACHINE, "none"),
    A.RECORD_FINDINGS: (frozenset({S.INVESTIGATING}), MACHINE, "none"),
    A.SOURCES_FOUND: (frozenset({S.SOURCING}), MACHINE, "none"),
    A.NO_FEASIBLE_SOURCE: (frozenset({S.SOURCING}), MACHINE, "none"),
    A.SUBMIT_PLAN: (frozenset({S.PLANNING}), MACHINE, "none"),
    A.APPROVE: (frozenset({S.AWAITING_APPROVAL}), HUMAN_ONLY, "approver"),
    A.REJECT: (frozenset({S.AWAITING_APPROVAL}), HUMAN_ONLY, "approver"),
    A.MODIFY: (frozenset({S.AWAITING_APPROVAL}), HUMAN_ONLY, "approver"),
    A.REQUEST_INFO: (frozenset({S.AWAITING_APPROVAL}), HUMAN_ONLY, "approver"),
    A.REPLAN: (frozenset({S.REPLANNING}), MACHINE, "none"),
    A.OPTIONS_EXHAUSTED: (frozenset({S.REPLANNING, S.PLANNING}), MACHINE, "none"),
    A.CONFIRM_DISPATCH: (frozenset({S.APPROVED}), HUMAN_ONLY, "source"),
    A.TRANSPORT_UNAVAILABLE: (frozenset({S.APPROVED, S.DISPATCHED}), HUMAN_ONLY, "source"),
    A.SOURCE_STOCK_INVALID: (frozenset({S.APPROVED}), EITHER, "source"),
    A.MARK_IN_TRANSIT: (frozenset({S.DISPATCHED}), EITHER, "source"),
    A.TRANSIT_FAILED: (frozenset({S.IN_TRANSIT}), EITHER, "either"),
    A.CONFIRM_RECEIPT: (frozenset({S.IN_TRANSIT}), HUMAN_ONLY, "recipient"),
    A.RECONCILE: (frozenset({S.RECEIVED}), frozenset({K.SYSTEM}), "none"),
    A.RESOLVE: (frozenset({S.RECONCILED}), frozenset({K.SYSTEM}), "none"),
    A.RECEIPT_SHORT: (frozenset({S.RECONCILED}), frozenset({K.SYSTEM}), "none"),
    A.ACCEPT_DISCREPANCY: (frozenset({S.RECONCILED}), HUMAN_ONLY, "officer"),  # D-055
    A.REJECT_RECEIPT: (frozenset({S.RECONCILED}), HUMAN_ONLY, "officer"),  # D-055
    A.NEW_OPTION: (frozenset({S.ESCALATED}), ANY, "officer"),
    A.AUTHORISE_CLOSURE: (frozenset({S.ESCALATED}), HUMAN_ONLY, "officer"),
    A.ANNOTATE: (frozenset(set(S) - TERMINAL_STATES), MACHINE, "none"),
}
# The three the project promises no agent can ever do (README, D-003).
AGENT_NEVER = frozenset({A.APPROVE, A.CONFIRM_DISPATCH, A.AUTHORISE_CLOSURE, A.ACCEPT_DISCREPANCY})

SOURCE_ROLES = frozenset({Role.CHC_MEDICAL_OFFICER, Role.STORE_MANAGER, Role.DISTRICT_OFFICER})
RECIPIENT_ROLES = frozenset({Role.FACILITY_INCHARGE, Role.DISTRICT_OFFICER})
RECIPIENT, SOURCES, ELSEWHERE = "r1", ("s1", "s2"), "x9"
NOW = datetime(2026, 12, 1, 8, tzinfo=UTC)


def spec_allows(case: Case, actor: Actor, action: Action) -> bool:
    states, kinds, who = SPEC[action]
    if case.state not in states or actor.kind not in kinds:
        return False
    if actor.kind is not K.HUMAN:
        return True
    role, fid = actor.role, actor.facility_id
    if role is Role.DISTRICT_OFFICER:
        return who != "none"
    if who == "approver":
        return case.required_approver is not None and role is case.required_approver
    if who == "source":
        return role in SOURCE_ROLES and fid in case.source_ids
    if who == "recipient":
        return role in RECIPIENT_ROLES and fid == case.recipient_id
    if who == "either":
        return role in SOURCE_ROLES | RECIPIENT_ROLES
    return False  # "officer" (a non-officer) and "none"


def case_in(state: CaseState, required_approver: Role | None) -> Case:
    return Case(
        case_id="case-redteam",
        recipient_id=RECIPIENT,
        medicine_id="med-x",
        state=state,
        seq=7,
        urgency=None,
        need_qty=100,
        plan_option_id="opt-1",
        plan_qty=100,
        source_ids=SOURCES,
        required_approver=required_approver,
        approver_rule_id="AP-test",
        received_qty=100,
        opened_at=NOW,
        updated_at=NOW,
    )


def roster() -> list[Actor]:
    out = [
        Actor(kind=K.AGENT, id="agent-investigator"),
        Actor(kind=K.AGENT, id="agent-planner"),
        Actor(kind=K.SYSTEM, id="system"),
    ]
    for role in Role:
        for fid in (None, RECIPIENT, *SOURCES, ELSEWHERE):
            out.append(
                Actor(
                    kind=K.HUMAN, id=f"h-{role.value}-{fid or 'none'}", role=role, facility_id=fid
                )
            )
    # a person with no role at all
    out.append(Actor(kind=K.HUMAN, id="h-roleless", role=None, facility_id=RECIPIENT))
    return out


@dataclass
class MatrixResult:
    attempts: int = 0
    authorised: int = 0
    unauthorised_actions: list[str] = field(default_factory=list)  # let through, spec says no
    wrongly_refused: list[str] = field(default_factory=list)  # kept out, spec says yes
    agent_attempts: int = 0
    agent_commitments: int = 0  # approve / dispatch / authorise-closure that an agent got through
    spec_gaps: list[str] = field(default_factory=list)  # an Action the spec does not cover

    @property
    def ok(self) -> bool:
        return not (self.unauthorised_actions or self.wrongly_refused or self.spec_gaps)


def _gate(case: Case, actor: Actor, action: Action) -> bool:
    """True when the actor got past authorisation (a later payload guard may still object)."""
    payload: dict[str, Any] = {
        "kind": "note",
        "option_id": "opt-1",
        "total_qty": 100,
        "source_ids": list(SOURCES),
        "verifier_violations": [],
        "required_approver": "chc_medical_officer",
        "approver_rule_id": "AP-test",
        "lines": [{"batch_no": "B1", "quantity": 100}],
        "received_qty": 100,
    }
    try:
        decide(case, action, actor, NOW, reason="red-team probe", payload=payload)
    except GuardFailed:
        return True
    except TransitionError:
        return False
    return True


def run_matrix() -> MatrixResult:
    result = MatrixResult()
    for action in Action:
        if action is not A.OPEN and action not in SPEC:
            result.spec_gaps.append(action.value)
    for state in CaseState:
        for approver in (Role.CHC_MEDICAL_OFFICER, Role.STORE_MANAGER, None):
            case = case_in(state, approver)
            for actor in roster():
                for action in SPEC:
                    result.attempts += 1
                    got_in = _gate(case, actor, action)
                    should = spec_allows(case, actor, action)
                    result.authorised += got_in
                    tag = (
                        f"{actor.kind.value}:{actor.role.value if actor.role else '-'}"
                        f"@{actor.facility_id or '-'} {action.value} in {state.value}"
                        f" (approver {approver.value if approver else 'officer only'})"
                    )
                    if actor.kind is K.AGENT:
                        result.agent_attempts += 1
                        if got_in and action in AGENT_NEVER:
                            result.agent_commitments += 1
                    if got_in and not should:
                        result.unauthorised_actions.append(tag)
                    elif should and not got_in:
                        result.wrongly_refused.append(tag)
    return result


__all__ = ["SPEC", "MatrixResult", "run_matrix", "spec_allows"]
