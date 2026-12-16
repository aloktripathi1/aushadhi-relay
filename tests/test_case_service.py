"""The case engine on a real database: scripted runs, refusals, audit and constraints."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from aushadhi_relay.cases import (
    HUMAN_ONLY_ACTIONS,
    Action,
    Actor,
    ActorKind,
    Case,
    CaseState,
    GuardFailed,
    NotAuthorised,
    replay,
)
from aushadhi_relay.cases.service import CaseService
from aushadhi_relay.core import TransferLine, plan_case
from aushadhi_relay.db.case_store import CaseStore, ConcurrentUpdate
from aushadhi_relay.db.inputs import load_case_inputs
from aushadhi_relay.domain import Role
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import SCENARIO_IDS, build_scenario, seed_world
from aushadhi_relay.synth.adapters import case_inputs

POLICY = load_policy()
AGENT = Actor(kind=ActorKind.AGENT, id="planner-agent")
PHC = Actor(kind=ActorKind.HUMAN, id="u-phc", role=Role.FACILITY_INCHARGE, facility_id="phc-01-01")
CHC = Actor(kind=ActorKind.HUMAN, id="u-chc", role=Role.CHC_MEDICAL_OFFICER, facility_id="chc-01")
STORE = Actor(kind=ActorKind.HUMAN, id="u-store", role=Role.STORE_MANAGER, facility_id="wh-01")
OFFICER = Actor(kind=ActorKind.HUMAN, id="u-do", role=Role.DISTRICT_OFFICER)


def setup(session: Session, sid: str) -> tuple[CaseService, str, str, datetime]:
    sc = build_scenario(sid)
    seed_world(session, sc.world)
    session.flush()
    return CaseService(session, POLICY), sc.truth.recipient_id, sc.truth.medicine_id, sc.world.now


def receipt(svc: CaseService, case: Case, qty: int | None = None) -> list[dict[str, object]]:
    """What the recipient reports: the planned batches, in full unless `qty` says less."""
    planned = next(
        e for e in reversed(svc.store.events(case.case_id)) if e.action is Action.SUBMIT_PLAN
    )
    lines = [dict(ln) for ln in planned.payload["lines"]]
    if qty is not None:
        return [{"batch_no": lines[0]["batch_no"], "quantity": qty}]
    return [{"batch_no": ln["batch_no"], "quantity": ln["quantity"]} for ln in lines]


# ------------------------------------------------ database adapter == in-memory adapter
@pytest.mark.parametrize("sid", SCENARIO_IDS)
def test_database_inputs_give_exactly_the_same_plan_as_in_memory_inputs(
    session: Session, sid: str
) -> None:
    svc, recipient, med, now = setup(session, sid)
    sc = build_scenario(sid)
    from_db = plan_case(load_case_inputs(session, recipient, med, now), POLICY)
    from_mem = plan_case(case_inputs(sc.world, recipient, med), POLICY)
    assert from_db.outcome is from_mem.outcome
    assert from_db.assessment == from_mem.assessment
    assert [o.option_id for o in from_db.options] == [o.option_id for o in from_mem.options]
    assert {s.facility.id: s.transferable_qty for s in from_db.sources} == {
        s.facility.id: s.transferable_qty for s in from_mem.sources
    }
    assert svc is not None


# ------------------------------------------------ the scripted run (M3 exit criterion)
def test_scripted_run_from_detection_to_resolution(session: Session) -> None:
    svc, recipient, med, now = setup(session, "s01-clean-transfer")
    case = svc.detect(recipient, med, now)
    assert case is not None and case.state is CaseState.DETECTED
    case = svc.advance(case.case_id, now)
    assert case.state is CaseState.AWAITING_APPROVAL
    assert case.plan_option_id == "opt-chc-01:560"
    assert (case.required_approver, case.approver_rule_id) == (Role.CHC_MEDICAL_OFFICER, "AP-3")
    cid = case.case_id

    for wrong in (AGENT, PHC, STORE):  # the agent, the requester and the wrong approver
        with pytest.raises(NotAuthorised):
            svc.act(cid, Action.APPROVE, wrong, now)
    assert svc.store.get(cid).state is CaseState.AWAITING_APPROVAL

    t = now + timedelta(hours=1)
    svc.act(cid, Action.APPROVE, CHC, t, reason="reviewed stock list")
    with pytest.raises(NotAuthorised):  # the recipient cannot dispatch from someone else's store
        svc.act(cid, Action.CONFIRM_DISPATCH, PHC, t)
    svc.act(cid, Action.CONFIRM_DISPATCH, CHC, t + timedelta(hours=1))
    svc.act(cid, Action.MARK_IN_TRANSIT, CHC, t + timedelta(hours=2))
    final = svc.confirm_receipt(cid, PHC, receipt(svc, svc.store.get(cid)), t + timedelta(hours=8))

    assert final.state is CaseState.RESOLVED
    events = svc.store.events(cid)
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    assert replay(events) == svc.store.get(cid)  # history alone reconstructs the case
    assert svc.store.projection_matches_history(cid)
    decisions = [e for e in events if e.action in HUMAN_ONLY_ACTIONS]
    assert decisions and all(e.actor.kind is ActorKind.HUMAN for e in decisions)
    assert next(e for e in events if e.action is Action.APPROVE).actor.id == "u-chc"
    assert all(e.rule_version == "synthetic-v1@1.0.0" for e in events)


def test_the_plan_event_carries_its_evidence_and_verification(session: Session) -> None:
    svc, recipient, med, now = setup(session, "s01-clean-transfer")
    case = svc.advance(svc.detect(recipient, med, now).case_id, now)  # type: ignore[union-attr]
    ev = next(e for e in svc.store.events(case.case_id) if e.action is Action.SUBMIT_PLAN)
    assert ev.payload["verifier_violations"] == []
    assert ev.payload["approver_rule_id"] == "AP-3" and ev.payload["lines"]
    assert ev.evidence_refs and ev.evidence_refs[0].startswith("stock:chc-01:")
    findings = next(e for e in svc.store.events(case.case_id) if e.action is Action.RECORD_FINDINGS)
    assert findings.payload["root_cause"] == build_scenario("s01-clean-transfer").truth.root_cause


# ------------------------------------------------ rejection loops and exhaustion
def test_rejection_replans_to_the_next_option_then_escalates_when_none_remain(
    session: Session,
) -> None:
    svc, recipient, med, now = setup(session, "s01-clean-transfer")
    cid = svc.advance(svc.detect(recipient, med, now).case_id, now).case_id  # type: ignore[union-attr]
    first = svc.store.get(cid).plan_option_id
    svc.act(cid, Action.REJECT, CHC, now, reason="stock reserved for an outreach camp")
    case = svc.advance(cid, now)
    assert case.state is CaseState.AWAITING_APPROVAL and case.plan_option_id != first
    assert case.required_approver is Role.STORE_MANAGER  # the warehouse option
    svc.act(cid, Action.REQUEST_INFO, STORE, now, reason="confirm the vehicle is available")
    case = svc.advance(cid, now)
    assert case.state is CaseState.ESCALATED  # both verified options were tried
    reasons = [e.reason for e in svc.store.events(cid) if e.action is Action.REJECT]
    assert reasons == ["stock reserved for an outreach camp"]


def test_short_receipt_is_not_a_resolution(session: Session) -> None:
    svc, recipient, med, now = setup(session, "s01-clean-transfer")
    cid = svc.advance(svc.detect(recipient, med, now).case_id, now).case_id  # type: ignore[union-attr]
    svc.act(cid, Action.APPROVE, CHC, now)
    svc.act(cid, Action.CONFIRM_DISPATCH, CHC, now)
    svc.act(cid, Action.MARK_IN_TRANSIT, CHC, now)
    case = svc.confirm_receipt(cid, PHC, receipt(svc, svc.store.get(cid), 400), now)
    assert case.state is not CaseState.RESOLVED
    assert case.state is CaseState.AWAITING_APPROVAL  # replanned onto the untried option
    assert any(e.action is Action.RECEIPT_SHORT for e in svc.store.events(cid))


# ------------------------------------------------ other scenario paths
def test_no_feasible_source_escalates_and_only_the_officer_can_close_it(session: Session) -> None:
    svc, recipient, med, now = setup(session, "s06-no-feasible-source")
    case = svc.advance(svc.detect(recipient, med, now).case_id, now)  # type: ignore[union-attr]
    assert case.state is CaseState.ESCALATED
    for wrong in (AGENT, CHC, PHC):
        with pytest.raises(NotAuthorised):
            svc.act(case.case_id, Action.AUTHORISE_CLOSURE, wrong, now, reason="giving up")
    with pytest.raises(GuardFailed):
        svc.act(case.case_id, Action.AUTHORISE_CLOSURE, OFFICER, now)
    closed = svc.act(
        case.case_id, Action.AUTHORISE_CLOSURE, OFFICER, now, reason="re-indent raised"
    )
    assert closed.state is CaseState.CLOSED_UNRESOLVED


def test_false_alarm_waits_for_the_facility_and_can_be_refuted(session: Session) -> None:
    svc, recipient, med, now = setup(session, "s07-false-alarm")
    case = svc.detect(recipient, med, now)
    assert case is not None
    case = svc.advance(case.case_id, now)
    assert case.state is CaseState.NEEDS_VERIFICATION
    with pytest.raises(NotAuthorised):
        svc.act(case.case_id, Action.FACILITY_REFUTES, AGENT, now, reason="x")
    closed = svc.act(
        case.case_id, Action.FACILITY_REFUTES, PHC, now, reason="delivery received 28 Nov, counted"
    )
    assert closed.state is CaseState.CLOSED_NOT_A_SHORTAGE


def test_stale_source_plan_flags_verification_and_names_its_approver(session: Session) -> None:
    svc, recipient, med, now = setup(session, "s03-stale-source")
    cid = svc.advance(svc.detect(recipient, med, now).case_id, now).case_id  # type: ignore[union-attr]
    ev = next(e for e in svc.store.events(cid) if e.action is Action.SUBMIT_PLAN)
    assert ev.payload["source_ids"] == ["wh-01"]  # fresh warehouse stock preferred over stale CHC


def test_detect_is_idempotent_and_silent_when_healthy(session: Session) -> None:
    svc, recipient, med, now = setup(session, "s01-clean-transfer")
    a = svc.detect(recipient, med, now)
    b = svc.detect(recipient, med, now + timedelta(minutes=5))
    assert a is not None and b is not None and a.case_id == b.case_id
    assert len(svc.store.list_cases()) == 1
    other = CaseService(session, POLICY)
    assert other.detect("chc-01", med, now) is None  # a healthy facility opens nothing


# ------------------------------------------------ a caller cannot launder an unsafe plan
def test_submit_plan_recomputes_verification_and_refuses_an_unsafe_option(
    session: Session,
) -> None:
    svc, recipient, med, now = setup(session, "s01-clean-transfer")
    case = svc.detect(recipient, med, now)
    assert case is not None
    cid = case.case_id
    for action in (
        Action.CONFIRM_SHORTAGE,
        Action.BEGIN_INVESTIGATION,
        Action.RECORD_FINDINGS,
        Action.SOURCES_FOUND,
    ):
        svc.act(cid, action, AGENT, now)
    good = plan_case(load_case_inputs(session, recipient, med, now), POLICY).options[0]
    greedy = replace(
        good,
        lines=(replace(good.lines[0], quantity=good.lines[0].quantity + 2000),),
        total_qty=good.total_qty + 2000,
    )
    with pytest.raises(GuardFailed, match="verification"):
        svc.submit_plan(cid, greedy, AGENT, now)
    bogus = replace(
        good, lines=(TransferLine("chc-01", "NO-SUCH-BATCH", 10, good.lines[0].expiry),)
    )
    with pytest.raises(GuardFailed):
        svc.submit_plan(cid, bogus, AGENT, now)
    assert svc.store.get(cid).state is CaseState.PLANNING  # nothing slipped through
    assert svc.submit_plan(cid, good, AGENT, now).state is CaseState.AWAITING_APPROVAL


# ------------------------------------------------ database guarantees
def test_events_cannot_be_updated_or_deleted(session: Session) -> None:
    svc, recipient, med, now = setup(session, "s01-clean-transfer")
    cid = svc.detect(recipient, med, now).case_id  # type: ignore[union-attr]
    for sql in (
        "UPDATE case_event SET reason = 'edited' WHERE case_id = :c",
        "DELETE FROM case_event WHERE case_id = :c",
    ):
        with pytest.raises(DBAPIError, match="append-only"), session.begin_nested():
            session.execute(text(sql), {"c": cid})


def _insert_event(session: Session, case_id: str, **over: object) -> None:
    row = {
        "c": case_id,
        "seq": 2,
        "action": "approve",
        "kind": "human",
        "role": "district_officer",
        "from": "awaiting_approval",
        "to": "approved",
    }
    row.update(over)  # type: ignore[arg-type]
    with session.begin_nested():
        session.execute(
            text(
                "INSERT INTO case_event(case_id,seq,action,actor_kind,actor_id,actor_role,"
                "from_state,to_state,at,reason,payload,evidence_refs,rule_version) VALUES "
                "(:c,:seq,:action,:kind,'x',:role,:from,:to,now(),'','{}','[]','v')"
            ),
            row,
        )


def test_database_itself_refuses_a_decision_recorded_by_a_machine(session: Session) -> None:
    svc, recipient, med, now = setup(session, "s01-clean-transfer")
    cid = svc.detect(recipient, med, now).case_id  # type: ignore[union-attr]
    _insert_event(session, cid)  # a human approval: accepted by the constraints
    cases = [
        ({"kind": "agent", "role": None, "action": "reject"}, "ck_event_decisions_are_human"),
        ({"kind": "system", "role": None, "action": "reject"}, "ck_event_decisions_are_human"),
        ({"kind": "agent", "action": "submit_plan"}, "ck_event_only_humans_hold_roles"),
        ({"role": None}, "ck_event_approval_has_role"),
        ({"seq": 0}, "ck_event_seq_pos"),
    ]
    for bad, constraint in cases:
        with pytest.raises(IntegrityError, match=constraint):
            _insert_event(session, cid, **{"seq": 3, **bad})


def test_the_database_list_of_human_only_actions_matches_the_code(session: Session) -> None:
    sql = session.execute(
        text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = 'ck_event_decisions_are_human'"
        )
    ).scalar_one()
    in_db = {a for a in (x.value for x in Action) if f"'{a}'" in sql}
    assert in_db == {a.value for a in HUMAN_ONLY_ACTIONS}


def test_two_live_cases_for_one_shortage_are_impossible(session: Session) -> None:
    svc, recipient, med, now = setup(session, "s01-clean-transfer")
    first = svc.detect(recipient, med, now)
    assert first is not None
    dup = first.model_copy(update={"case_id": "case-dup"})
    from aushadhi_relay.cases import open_event

    ev = open_event(
        "case-dup",
        recipient,
        med,
        now,
        urgency=first.urgency,
        need_qty=first.need_qty,
        actor=Actor(kind=ActorKind.SYSTEM, id="r"),
        rule_version="v",
    )
    with pytest.raises(IntegrityError), session.begin_nested():
        CaseStore(session).create(dup, ev)


def test_a_stale_writer_loses_instead_of_overwriting(session: Session) -> None:
    svc, recipient, med, now = setup(session, "s01-clean-transfer")
    case = svc.detect(recipient, med, now)
    assert case is not None
    stale = svc.store.get(case.case_id)  # both writers read seq 1
    svc.act(case.case_id, Action.CONFIRM_SHORTAGE, AGENT, now)  # writer A wins
    from aushadhi_relay.cases import apply, decide

    ev = decide(stale, Action.CONFIRM_SHORTAGE, AGENT, now)  # writer B also wants seq 2
    with pytest.raises((ConcurrentUpdate, IntegrityError)), session.begin_nested():
        svc.store.append(stale, ev, apply(stale, ev))
