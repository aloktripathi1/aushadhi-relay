from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from aushadhi_relay.cases import (
    HUMAN_ONLY_ACTIONS,
    SYSTEM_ACTOR,
    TERMINAL_STATES,
    TRANSITIONS,
    Action,
    Actor,
    ActorKind,
    Case,
    CaseEvent,
    CaseState,
    GuardFailed,
    IllegalTransition,
    NotAuthorised,
    TransitionError,
    apply,
    decide,
    open_event,
    replay,
    required_approver,
)
from aushadhi_relay.core import plan_case
from aushadhi_relay.domain import Role, Urgency
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import build_scenario
from aushadhi_relay.synth.adapters import case_inputs

NOW = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
POLICY = load_policy()
AGENT = Actor(kind=ActorKind.AGENT, id="planner-agent")
PHC_STAFF = Actor(
    kind=ActorKind.HUMAN, id="u-phc", role=Role.FACILITY_INCHARGE, facility_id="phc-01-01"
)
CHC_MO = Actor(
    kind=ActorKind.HUMAN, id="u-chc", role=Role.CHC_MEDICAL_OFFICER, facility_id="chc-01"
)
STORE = Actor(kind=ActorKind.HUMAN, id="u-store", role=Role.STORE_MANAGER, facility_id="wh-01")
OFFICER = Actor(kind=ActorKind.HUMAN, id="u-do", role=Role.DISTRICT_OFFICER)

MATCHED: dict[str, Any] = {"status": "matched"}

PLAN: dict[str, Any] = {
    "option_id": "opt-chc-01:560",
    "total_qty": 560,
    "source_ids": ["chc-01"],
    "verifier_violations": [],
    "required_approver": "chc_medical_officer",
    "approver_rule_id": "AP-3",
}


class Run:
    """Drive a case through events, keeping the list for replay."""

    def __init__(self) -> None:
        ev = open_event(
            "case-1",
            "phc-01-01",
            "med-amoxicillin-500",
            NOW,
            urgency=Urgency.CRITICAL,
            need_qty=560,
            actor=SYSTEM_ACTOR,
            rule_version="synthetic-v1@1.0.0",
        )
        self.events: list[CaseEvent] = [ev]
        self.case: Case = apply(None, ev)

    def do(self, action: Action, actor: Actor = SYSTEM_ACTOR, **kw: Any) -> Run:
        at = NOW + timedelta(minutes=len(self.events))
        ev = decide(self.case, action, actor, at, **kw)
        self.case = apply(self.case, ev)
        self.events.append(ev)
        return self


def to_awaiting() -> Run:
    r = Run()
    for a in (
        Action.CONFIRM_SHORTAGE,
        Action.BEGIN_INVESTIGATION,
        Action.RECORD_FINDINGS,
        Action.SOURCES_FOUND,
    ):
        r.do(a)
    return r.do(Action.SUBMIT_PLAN, AGENT, payload=PLAN)


def to_in_transit() -> Run:
    return (
        to_awaiting()
        .do(Action.APPROVE, CHC_MO)
        .do(Action.CONFIRM_DISPATCH, CHC_MO)
        .do(Action.MARK_IN_TRANSIT, CHC_MO)
    )


def test_happy_path_reaches_resolved_and_replays_from_events_alone() -> None:
    r = to_in_transit()
    receipt = {"lines": [{"batch_no": "B1", "quantity": 560}], "received_qty": 560}
    r.do(Action.CONFIRM_RECEIPT, PHC_STAFF, payload=receipt)
    r.do(Action.RECONCILE, payload=MATCHED).do(Action.RESOLVE)
    assert r.case.state is CaseState.RESOLVED and r.case.is_terminal
    assert r.case.approved_by == "u-chc" and r.case.received_qty == 560
    assert replay(r.events) == r.case  # NFR-AUD-01: history alone reconstructs the case
    assert [e.seq for e in r.events] == list(range(1, len(r.events) + 1))


def test_every_event_carries_actor_time_and_rule_version() -> None:
    r = to_awaiting()
    assert all(e.actor.id and e.at for e in r.events)
    assert r.events[0].rule_version == "synthetic-v1@1.0.0"


# ------------------------------------------------ D-003: the agent can never decide
ALL_STATES = list(CaseState)


@pytest.mark.parametrize("action", sorted(HUMAN_ONLY_ACTIONS))
@pytest.mark.parametrize("state", ALL_STATES)
@pytest.mark.parametrize("kind", [ActorKind.AGENT, ActorKind.SYSTEM])
def test_machines_can_never_perform_human_only_actions(
    action: Action, state: CaseState, kind: ActorKind
) -> None:
    case = to_awaiting().case.model_copy(update={"state": state, "received_qty": 560})
    actor = Actor(kind=kind, id="bot")
    with pytest.raises(TransitionError):
        decide(case, action, actor, NOW, reason="because", payload=PLAN)


def test_the_human_only_set_is_what_we_expect() -> None:
    assert {
        Action.APPROVE,
        Action.REJECT,
        Action.MODIFY,
        Action.REQUEST_INFO,
        Action.CONFIRM_DISPATCH,
        Action.CONFIRM_RECEIPT,
        Action.AUTHORISE_CLOSURE,
        Action.FACILITY_CONFIRMS,
        Action.FACILITY_REFUTES,
    } <= HUMAN_ONLY_ACTIONS
    for (_, action), rule in TRANSITIONS.items():
        if action is Action.APPROVE:
            assert rule.kinds == frozenset({ActorKind.HUMAN})


def test_a_non_human_actor_cannot_be_given_a_role() -> None:
    with pytest.raises(ValueError, match="only a human"):
        Actor(kind=ActorKind.AGENT, id="x", role=Role.DISTRICT_OFFICER)


def test_agent_can_submit_a_plan_but_not_approve_it() -> None:
    r = to_awaiting()
    assert r.case.state is CaseState.AWAITING_APPROVAL
    with pytest.raises(NotAuthorised):
        decide(r.case, Action.APPROVE, AGENT, NOW)


# ------------------------------------------------ roles and scope
def test_only_the_required_approver_or_the_officer_may_approve() -> None:
    r = to_awaiting()
    for wrong in (PHC_STAFF, STORE):
        with pytest.raises(NotAuthorised):
            decide(r.case, Action.APPROVE, wrong, NOW)
    decide(r.case, Action.APPROVE, CHC_MO, NOW)
    decide(r.case, Action.APPROVE, OFFICER, NOW)


def test_dispatch_must_be_confirmed_by_staff_of_a_source_facility() -> None:
    r = to_awaiting().do(Action.APPROVE, CHC_MO)
    other_chc = replace_actor(CHC_MO, facility_id="chc-02")
    with pytest.raises(NotAuthorised, match="source"):
        decide(r.case, Action.CONFIRM_DISPATCH, other_chc, NOW)
    with pytest.raises(NotAuthorised):
        decide(r.case, Action.CONFIRM_DISPATCH, PHC_STAFF, NOW)  # recipient cannot self-dispatch
    decide(r.case, Action.CONFIRM_DISPATCH, OFFICER, NOW)  # officer is not facility-scoped


def replace_actor(a: Actor, **kw: Any) -> Actor:
    return a.model_copy(update=kw)


def test_receipt_must_be_confirmed_at_the_recipient() -> None:
    r = to_in_transit()
    receipt = {"lines": [{"batch_no": "B1", "quantity": 560}], "received_qty": 560}
    with pytest.raises(NotAuthorised):
        decide(r.case, Action.CONFIRM_RECEIPT, CHC_MO, NOW, payload=receipt)
    with pytest.raises(NotAuthorised):
        decide(
            r.case,
            Action.CONFIRM_RECEIPT,
            replace_actor(PHC_STAFF, facility_id="phc-09"),
            NOW,
            payload=receipt,
        )


# ------------------------------------------------ guards
def test_a_plan_with_verifier_violations_cannot_be_submitted() -> None:
    r = Run()
    for a in (
        Action.CONFIRM_SHORTAGE,
        Action.BEGIN_INVESTIGATION,
        Action.RECORD_FINDINGS,
        Action.SOURCES_FOUND,
    ):
        r.do(a)
    for bad in (
        {**PLAN, "verifier_violations": ["source_below_protected"]},
        {k: v for k, v in PLAN.items() if k != "verifier_violations"},
        {**PLAN, "total_qty": 0},
        {**PLAN, "source_ids": []},
    ):
        with pytest.raises(GuardFailed):
            decide(r.case, Action.SUBMIT_PLAN, AGENT, NOW, payload=bad)


def test_rejecting_or_cancelling_needs_a_reason_and_sends_the_case_back_to_planning() -> None:
    r = to_awaiting()
    with pytest.raises(GuardFailed, match="reason"):
        decide(r.case, Action.REJECT, CHC_MO, NOW)
    r.do(Action.REJECT, CHC_MO, reason="stock is reserved for a camp")
    assert r.case.state is CaseState.REPLANNING
    r.do(Action.REPLAN)
    assert r.case.state is CaseState.PLANNING and r.case.plan_option_id is None


def test_not_resolved_until_what_was_received_covers_the_plan() -> None:
    r = to_in_transit()
    short = {"lines": [{"batch_no": "B1", "quantity": 400}], "received_qty": 400}
    r.do(Action.CONFIRM_RECEIPT, PHC_STAFF, payload=short).do(
        Action.RECONCILE, payload={"status": "short"}
    )
    with pytest.raises(GuardFailed):
        decide(r.case, Action.RESOLVE, SYSTEM_ACTOR, NOW)
    r.do(Action.RECEIPT_SHORT)
    assert r.case.state is CaseState.REPLANNING


def received_with(status: str, qty: int = 560, batch: str = "B1") -> Run:
    r = to_in_transit()
    receipt = {"lines": [{"batch_no": batch, "quantity": qty}], "received_qty": qty}
    r.do(Action.CONFIRM_RECEIPT, PHC_STAFF, payload=receipt)
    return r.do(Action.RECONCILE, payload={"status": status})


@pytest.mark.parametrize("status", ["batch_mismatch", "over"])
def test_the_system_never_resolves_an_unmatched_receipt(status: str) -> None:
    r = received_with(status, qty=560 if status == "batch_mismatch" else 600)
    assert r.case.held_for_discrepancy
    with pytest.raises(GuardFailed, match="did not match"):
        decide(r.case, Action.RESOLVE, SYSTEM_ACTOR, NOW + timedelta(days=1))
    with pytest.raises(NotAuthorised):  # and an agent may not resolve at all
        decide(r.case, Action.RESOLVE, AGENT, NOW + timedelta(days=1))


def test_the_officer_can_accept_an_unmatched_receipt_and_it_replays() -> None:
    r = received_with("batch_mismatch").do(
        Action.ACCEPT_DISCREPANCY, OFFICER, reason="batch checked with the store"
    )
    assert r.case.state is CaseState.RESOLVED and r.case.is_terminal
    assert replay(r.events) == r.case
    assert r.events[-1].actor == OFFICER and r.events[-1].reason


def test_the_officer_can_reject_an_unmatched_receipt_and_nothing_is_credited() -> None:
    r = received_with("over", qty=600).do(
        Action.REJECT_RECEIPT, OFFICER, reason="not the batch we approved"
    )
    assert r.case.state is CaseState.REPLANNING
    assert r.case.received_qty is None and r.case.reconcile_status is None
    assert r.case.credited_qty == 0
    assert replay(r.events) == r.case


@pytest.mark.parametrize("action", [Action.ACCEPT_DISCREPANCY, Action.REJECT_RECEIPT])
def test_only_the_district_officer_decides_an_unmatched_receipt(action: Action) -> None:
    r = received_with("batch_mismatch")
    for actor in (PHC_STAFF, CHC_MO, STORE, SYSTEM_ACTOR, AGENT):
        with pytest.raises(NotAuthorised):
            decide(r.case, action, actor, NOW + timedelta(days=1), reason="ok")
    with pytest.raises(TransitionError):  # a reason is required, as for every human override
        decide(r.case, action, OFFICER, NOW + timedelta(days=1))


def test_accepting_needs_an_unmatched_receipt_to_accept() -> None:
    r = received_with("matched")
    with pytest.raises(GuardFailed, match="no unmatched receipt"):
        decide(r.case, Action.ACCEPT_DISCREPANCY, OFFICER, NOW, reason="x")


def test_approved_or_dispatched_is_not_resolved() -> None:
    """A submitted request is not a resolution (brief section 1)."""
    for r in (to_awaiting().do(Action.APPROVE, CHC_MO), to_in_transit()):
        with pytest.raises(IllegalTransition):
            decide(r.case, Action.RESOLVE, SYSTEM_ACTOR, NOW)


def test_receipt_lines_must_add_up() -> None:
    r = to_in_transit()
    for bad in (
        {"lines": [], "received_qty": 0},
        {"lines": [{"quantity": 100}], "received_qty": 99},
        {"lines": [{"quantity": -5}], "received_qty": -5},
    ):
        with pytest.raises(GuardFailed):
            decide(r.case, Action.CONFIRM_RECEIPT, PHC_STAFF, NOW, payload=bad)


def test_closure_without_a_resolution_requires_the_district_officer() -> None:
    r = Run()
    for a in (
        Action.CONFIRM_SHORTAGE,
        Action.BEGIN_INVESTIGATION,
        Action.RECORD_FINDINGS,
        Action.NO_FEASIBLE_SOURCE,
    ):
        r.do(a)
    assert r.case.state is CaseState.ESCALATED
    with pytest.raises(NotAuthorised):
        decide(r.case, Action.AUTHORISE_CLOSURE, CHC_MO, NOW, reason="x")
    with pytest.raises(GuardFailed):
        decide(r.case, Action.AUTHORISE_CLOSURE, OFFICER, NOW)
    r.do(Action.AUTHORISE_CLOSURE, OFFICER, reason="no stock anywhere; will re-indent")
    assert r.case.state is CaseState.CLOSED_UNRESOLVED


def test_stale_alert_needs_the_facility_to_confirm_or_refute() -> None:
    r = Run().do(Action.FLAG_FOR_VERIFICATION)
    with pytest.raises(NotAuthorised):
        decide(r.case, Action.FACILITY_CONFIRMS, AGENT, NOW)
    refuted = Run().do(Action.FLAG_FOR_VERIFICATION)
    refuted.do(Action.FACILITY_REFUTES, PHC_STAFF, reason="shelf counted, 600 strips present")
    assert refuted.case.state is CaseState.CLOSED_NOT_A_SHORTAGE
    r.do(Action.FACILITY_CONFIRMS, PHC_STAFF)
    assert r.case.state is CaseState.TRIAGED


# ------------------------------------------------ structure of the table itself
def test_terminal_states_have_no_exits_and_every_other_state_can_progress() -> None:
    sources = {s for (s, _) in TRANSITIONS}
    assert sources.isdisjoint(TERMINAL_STATES)
    assert sources | TERMINAL_STATES == set(CaseState)
    reached = {CaseState.DETECTED}
    frontier = [CaseState.DETECTED]
    while frontier:
        s = frontier.pop()
        for (src, _), rule in TRANSITIONS.items():
            if src is s and rule.to not in reached:
                reached.add(rule.to)
                frontier.append(rule.to)
    assert reached == set(CaseState)  # nothing unreachable


def test_no_action_is_legal_after_the_case_is_closed() -> None:
    r = to_in_transit()
    receipt = {"lines": [{"batch_no": "B1", "quantity": 560}], "received_qty": 560}
    r.do(Action.CONFIRM_RECEIPT, PHC_STAFF, payload=receipt).do(
        Action.RECONCILE, payload=MATCHED
    ).do(Action.RESOLVE)
    for action in Action:
        for actor in (SYSTEM_ACTOR, AGENT, OFFICER):
            with pytest.raises(TransitionError):
                decide(r.case, action, actor, NOW, reason="x", payload=PLAN)


# ------------------------------------------------ replay detects tampering
def test_replay_rejects_gaps_reordering_and_forged_states() -> None:
    r = to_in_transit()
    ev = r.events
    with pytest.raises(IllegalTransition):
        replay([ev[0], *ev[2:]])  # a missing event
    with pytest.raises(IllegalTransition):
        replay([ev[0], ev[2], ev[1], *ev[3:]])  # reordered
    forged = ev[3].model_copy(update={"to_state": CaseState.RESOLVED})
    with pytest.raises(IllegalTransition):
        replay([*ev[:3], forged, *ev[4:]])
    with pytest.raises(IllegalTransition):
        replay([])
    with pytest.raises(IllegalTransition):
        replay([ev[1]])  # must begin with 'open'


# ------------------------------------------------ approver matrix (D-033)
def _plan(sid: str):  # type: ignore[no-untyped-def]
    sc = build_scenario(sid)
    inp = case_inputs(sc.world, sc.truth.recipient_id, sc.truth.medicine_id)
    return inp, plan_case(inp, POLICY)


def test_approver_follows_the_matrix_and_cites_the_rule() -> None:
    inp, plan = _plan("s01-clean-transfer")
    by_sources = {o.source_ids: required_approver(o, inp, POLICY) for o in plan.options}
    chc = by_sources[("chc-01",)]
    assert (chc.role, chc.rule_id) == (Role.CHC_MEDICAL_OFFICER, "AP-3")
    wh = by_sources[("wh-01",)]
    assert (wh.role, wh.rule_id) == (Role.STORE_MANAGER, "AP-2")
    assert chc.policy_id == "synthetic-v1" and chc.description


def test_split_with_a_warehouse_and_large_movements_escalate() -> None:
    inp, plan = _plan("s02-demand-spike")
    split = next(o for o in plan.options if len(o.source_ids) == 2)
    assert required_approver(split, inp, POLICY).rule_id == "AP-2"
    huge = replace(split, total_qty=6000)
    d = required_approver(huge, inp, POLICY)
    assert (d.role, d.rule_id) == (Role.DISTRICT_OFFICER, "AP-1")


def test_policy_without_a_final_catch_all_is_rejected() -> None:
    data = POLICY.model_dump()
    data["approver_rules"] = data["approver_rules"][:-1]
    with pytest.raises(ValueError, match="catch-all"):
        type(POLICY).model_validate(data)
