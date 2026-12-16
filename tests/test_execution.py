"""Execution and exceptions (M5, D-048): dispatch details, reconciliation, transport, stale
plans, escalation reopening and the watchdog. All on a real database, with an injected clock."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from aushadhi_relay.cases import (
    HUMAN_ONLY_ACTIONS,
    SYSTEM_ACTOR,
    Action,
    Actor,
    ActorKind,
    CaseState,
    GuardFailed,
    NotAuthorised,
    replay,
)
from aushadhi_relay.cases.deadlines import MAX_LEVEL, WaitKind, deadline_for
from aushadhi_relay.cases.reconcile import Status, reconcile
from aushadhi_relay.cases.service import CaseService
from aushadhi_relay.chat.dispatcher import chat_observer
from aushadhi_relay.chat.model import MessageStatus
from aushadhi_relay.db.chat_store import ChatStore
from aushadhi_relay.db.repository import InventoryRepository
from aushadhi_relay.domain import Provenance, ProvenanceKind, Role, StockStatus
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import build_scenario, seed_world

POLICY = load_policy()
PHC = Actor(kind=ActorKind.HUMAN, id="u-phc", role=Role.FACILITY_INCHARGE, facility_id="phc-01-01")
CHC = Actor(kind=ActorKind.HUMAN, id="u-chc", role=Role.CHC_MEDICAL_OFFICER, facility_id="chc-01")
STORE = Actor(kind=ActorKind.HUMAN, id="u-store", role=Role.STORE_MANAGER, facility_id="wh-01")
OFFICER = Actor(kind=ActorKind.HUMAN, id="u-do", role=Role.DISTRICT_OFFICER)
H = timedelta(hours=1)


def start(
    session: Session, sid: str = "s01-clean-transfer", *, chat: bool = False
) -> tuple[CaseService, str, datetime]:
    sc = build_scenario(sid)
    seed_world(session, sc.world)
    session.flush()
    svc = CaseService(session, POLICY, observers=[chat_observer(session)] if chat else ())
    case = svc.detect(sc.truth.recipient_id, sc.truth.medicine_id, sc.world.now)
    assert case is not None
    return svc, svc.advance(case.case_id, sc.world.now).case_id, sc.world.now


def report_stock(
    session: Session,
    facility: str,
    medicine: str,
    at: datetime,
    *,
    status: StockStatus | None = None,
    quantity: int | None = None,
) -> None:
    """A facility files a fresh stock report (a new reading of every batch it holds)."""
    repo = InventoryRepository(session)
    fresh = Provenance(source="test-report", kind=ProvenanceKind.REPORTED, as_of=at, confidence=0.9)
    for b in repo.current_stock(facility, medicine):
        update: dict[str, object] = {"provenance": fresh}
        if status is not None:
            update["status"] = status
        if quantity is not None:
            update["quantity"] = quantity
        repo.add_stock([b.model_copy(update=update)])
    session.flush()


def to_dispatched(svc: CaseService, cid: str, at: datetime) -> None:
    svc.act(cid, Action.APPROVE, CHC, at)
    svc.act(cid, Action.CONFIRM_DISPATCH, CHC, at + H)


# ---------------------------------------------------------------- dispatch details (FR-EXE-02)
def test_dispatch_records_lines_vehicle_and_a_computed_eta(session: Session) -> None:
    svc, cid, now = start(session)
    svc.act(cid, Action.APPROVE, CHC, now)
    case = svc.act(cid, Action.CONFIRM_DISPATCH, CHC, now + H, payload={"vehicle": "UP32 AB 1234"})
    assert case.state is CaseState.DISPATCHED
    assert case.vehicle == "UP32 AB 1234" and case.dispatched_qty == case.plan_qty == 560
    assert case.eta is not None and case.eta > now + H  # distance and handling time, from policy
    event = svc.store.events(cid)[-1]
    assert event.payload["lines"] and event.payload["dispatched_qty"] == 560
    assert replay(svc.store.events(cid)) == svc.store.get(cid)


@pytest.mark.parametrize(
    "payload, message",
    [
        ({"eta": "2026-12-02T10:00:00"}, "time zone"),
        ({"eta": "not a date"}, "ISO"),
        ({"eta": "2000-01-01T00:00:00+00:00"}, "past"),
        ({"lines": []}, "non-empty"),
        ({"lines": [{"batch_no": "B", "quantity": 0}]}, "positive"),
        ({"lines": [{"batch_no": "", "quantity": 5}]}, "batch"),
        ({"vehicle": "x" * 200}, "short text"),
    ],
)
def test_malformed_dispatch_details_are_refused(
    session: Session, payload: dict[str, object], message: str
) -> None:
    svc, cid, now = start(session)
    svc.act(cid, Action.APPROVE, CHC, now)
    with pytest.raises(GuardFailed, match=message):
        svc.act(cid, Action.CONFIRM_DISPATCH, CHC, now + H, payload=payload)
    assert svc.store.get(cid).state is CaseState.APPROVED


# ---------------------------------------------------------------- reconciliation (FR-EXE-04)
LINE = {"batch_no": "B1", "quantity": 100}


def test_reconcile_statuses() -> None:
    assert reconcile([LINE], [LINE], [LINE]).status is Status.MATCHED
    short = reconcile([LINE], [LINE], [{"batch_no": "B1", "quantity": 60}])
    assert short.status is Status.SHORT and short.discrepancies[0].kind == "short"
    over = reconcile([LINE], [LINE], [{"batch_no": "B1", "quantity": 130}])
    assert over.status is Status.OVER and over.discrepancies[0].kind == "over"
    swapped = reconcile([LINE], [LINE], [{"batch_no": "B9", "quantity": 100}])
    kinds = {d.kind for d in swapped.discrepancies}
    assert swapped.status is Status.BATCH_MISMATCH and kinds == {"missing_batch", "unplanned_batch"}


def test_a_total_only_receipt_compares_totals_and_says_nothing_about_batches() -> None:
    got = reconcile([LINE], [LINE], [{"batch_no": "unspecified", "quantity": 100}])
    assert got.status is Status.MATCHED and got.discrepancies == ()
    short = reconcile([LINE], [LINE], [{"batch_no": "unspecified", "quantity": 40}])
    assert short.status is Status.SHORT and short.discrepancies == ()


def test_source_sent_less_than_planned_is_recorded() -> None:
    got = reconcile(
        [LINE], [{"batch_no": "B1", "quantity": 70}], [{"batch_no": "B1", "quantity": 70}]
    )
    assert got.status is Status.SHORT
    assert (got.planned_qty, got.dispatched_qty, got.received_qty) == (100, 70, 70)


def test_reconciliation_is_recorded_on_the_case(session: Session) -> None:
    svc, cid, now = start(session)
    to_dispatched(svc, cid, now)
    svc.act(cid, Action.MARK_IN_TRANSIT, CHC, now + 2 * H)
    lines = [{"batch_no": "WRONG-BATCH", "quantity": 560}]
    case = svc.confirm_receipt(cid, PHC, lines, now + 8 * H)
    # The quantity is right but the batch is not on the plan: a person decides (D-055).
    assert case.state is CaseState.RECONCILED and case.held_for_discrepancy
    rec = next(e for e in svc.store.events(cid) if e.action is Action.RECONCILE)
    assert rec.payload["status"] == "batch_mismatch" and rec.payload["discrepancies"]
    assert "batch_mismatch" in rec.reason  # visible in the timeline, not buried
    waiting = deadline_for(case, svc.store.events(cid), POLICY)
    assert waiting is not None and waiting.kind is WaitKind.DISCREPANCY


def test_the_officer_accepts_a_wrong_batch_and_the_case_resolves_with_a_name_on_it(
    session: Session,
) -> None:
    svc, cid, now = start(session)
    to_dispatched(svc, cid, now)
    svc.act(cid, Action.MARK_IN_TRANSIT, CHC, now + 2 * H)
    lines = [{"batch_no": "WRONG-BATCH", "quantity": 560}]
    svc.confirm_receipt(cid, PHC, lines, now + 8 * H)
    with pytest.raises(NotAuthorised):  # the recipient who reported it cannot accept it
        svc.act(cid, Action.ACCEPT_DISCREPANCY, PHC, now + 9 * H, reason="fine")
    case = svc.act(cid, Action.ACCEPT_DISCREPANCY, OFFICER, now + 9 * H, reason="checked the label")
    assert case.state is CaseState.RESOLVED
    last = svc.store.events(cid)[-1]
    assert last.actor.id == OFFICER.id and last.reason == "checked the label"


def test_the_officer_rejects_a_wrong_batch_and_the_case_is_replanned(session: Session) -> None:
    svc, cid, now = start(session)
    to_dispatched(svc, cid, now)
    svc.act(cid, Action.MARK_IN_TRANSIT, CHC, now + 2 * H)
    svc.confirm_receipt(cid, PHC, [{"batch_no": "WRONG-BATCH", "quantity": 560}], now + 8 * H)
    svc.act(cid, Action.REJECT_RECEIPT, OFFICER, now + 9 * H, reason="not the batch we approved")
    case = svc.advance(cid, now + 9 * H)
    assert case.state is not CaseState.RESOLVED and case.credited_qty == 0


def test_a_sweep_reminds_the_officer_about_an_unmatched_receipt(session: Session) -> None:
    svc, cid, now = start(session)
    to_dispatched(svc, cid, now)
    svc.act(cid, Action.MARK_IN_TRANSIT, CHC, now + 2 * H)
    svc.confirm_receipt(cid, PHC, [{"batch_no": "WRONG-BATCH", "quantity": 560}], now + 8 * H)
    late = now + 8 * H + timedelta(hours=POLICY.service_levels.escalation_review_hours + 2)
    report = svc.sweep(late)
    assert (cid, 1) in report.reminded and not report.errors
    assert svc.store.get(cid).state is CaseState.RECONCILED  # the watchdog never decides


def test_over_receipt_is_flagged_not_hidden(session: Session) -> None:
    svc, cid, now = start(session)
    to_dispatched(svc, cid, now)
    svc.act(cid, Action.MARK_IN_TRANSIT, CHC, now + 2 * H)
    case = svc.confirm_receipt(cid, PHC, [{"batch_no": "B", "quantity": 600}], now + 8 * H)
    rec = next(e for e in svc.store.events(cid) if e.action is Action.RECONCILE)
    assert rec.payload["status"] == "over" and case.state is CaseState.RECONCILED
    assert case.held_for_discrepancy  # more than planned is held for a person too (D-055)


def test_short_receipt_credits_what_arrived_and_replans_for_the_rest(session: Session) -> None:
    svc, cid, now = start(session)
    to_dispatched(svc, cid, now)
    svc.act(cid, Action.MARK_IN_TRANSIT, CHC, now + 2 * H)
    case = svc.confirm_receipt(cid, PHC, [{"batch_no": "B", "quantity": 400}], now + 8 * H)
    assert case.state is CaseState.AWAITING_APPROVAL
    assert case.credited_qty == 400 and case.plan_qty == 160  # only the remainder is requested
    assert case.dispatched_qty is None and case.eta is None  # this attempt has not been sent yet


def test_resolution_records_how_much_of_the_need_is_still_open(session: Session) -> None:
    svc, cid, now = start(session)
    to_dispatched(svc, cid, now)
    svc.act(cid, Action.MARK_IN_TRANSIT, CHC, now + 2 * H)
    planned = next(e for e in svc.store.events(cid) if e.action is Action.SUBMIT_PLAN)
    on_plan = [
        {"batch_no": ln["batch_no"], "quantity": ln["quantity"]} for ln in planned.payload["lines"]
    ]
    svc.confirm_receipt(cid, PHC, on_plan, now + 8 * H)
    resolved = next(e for e in svc.store.events(cid) if e.action is Action.RESOLVE)
    assert resolved.payload == {"remaining_need": 0}


# ------------------------------------------------------- transport unavailable (FR-EXC-03)
def test_transport_unavailable_returns_the_case_to_planning_with_a_reason(session: Session) -> None:
    svc, cid, now = start(session)
    first = svc.store.get(cid).plan_option_id
    svc.act(cid, Action.APPROVE, CHC, now)
    with pytest.raises(GuardFailed, match="reason"):
        svc.act(cid, Action.TRANSPORT_UNAVAILABLE, CHC, now + H)
    with pytest.raises(NotAuthorised):  # the recipient cannot report the source's transport
        svc.act(cid, Action.TRANSPORT_UNAVAILABLE, PHC, now + H, reason="no vehicle")
    svc.act(cid, Action.TRANSPORT_UNAVAILABLE, CHC, now + H, reason="ambulance out of service")
    case = svc.advance(cid, now + H)
    assert case.state is CaseState.AWAITING_APPROVAL and case.plan_option_id != first
    assert case.required_approver is Role.STORE_MANAGER  # the warehouse option


def test_transport_unavailable_is_a_human_only_decision() -> None:
    assert Action.TRANSPORT_UNAVAILABLE in HUMAN_ONLY_ACTIONS


def test_transport_can_fail_after_handover_too(session: Session) -> None:
    svc, cid, now = start(session)
    to_dispatched(svc, cid, now)
    svc.act(cid, Action.TRANSPORT_UNAVAILABLE, CHC, now + 2 * H, reason="vehicle broke down")
    assert svc.store.get(cid).state is CaseState.REPLANNING


# ---------------------------------------------------------------- stale approved plan (FR-EXC-02)
def test_dispatch_is_refused_when_the_source_stock_changed_after_approval(session: Session) -> None:
    svc, cid, now = start(session)
    sc = build_scenario("s01-clean-transfer")
    svc.act(cid, Action.APPROVE, CHC, now)
    with pytest.raises(NotAuthorised):  # a stranger cannot make the system check or invalidate
        svc.act(cid, Action.CONFIRM_DISPATCH, PHC, now + H)
    assert svc.store.get(cid).state is CaseState.APPROVED
    report_stock(session, "chc-01", sc.truth.medicine_id, now + H, status=StockStatus.QUARANTINED)
    case = svc.act(cid, Action.CONFIRM_DISPATCH, CHC, now + 2 * H)
    assert case.state is CaseState.REPLANNING  # nothing was dispatched
    invalid = svc.store.events(cid)[-1]
    assert invalid.action is Action.SOURCE_STOCK_INVALID and invalid.actor.kind is ActorKind.SYSTEM
    assert "batch_not_usable" in invalid.reason or "source_below_protected" in invalid.reason
    again = svc.advance(cid, now + 2 * H)
    assert again.state is CaseState.AWAITING_APPROVAL and again.approved_by is None
    assert again.required_approver is Role.STORE_MANAGER  # back to a human, on the next option


def test_the_sweep_catches_a_stale_approved_plan_before_anyone_dispatches(session: Session) -> None:
    svc, cid, now = start(session)
    sc = build_scenario("s01-clean-transfer")
    svc.act(cid, Action.APPROVE, CHC, now)
    report_stock(session, "chc-01", sc.truth.medicine_id, now + H, status=StockStatus.QUARANTINED)
    report = svc.sweep(now + 2 * H)
    assert report.invalidated == [cid] and not report.errors
    assert svc.store.get(cid).state is CaseState.AWAITING_APPROVAL


def test_a_still_valid_approved_plan_is_left_alone_even_as_days_pass(session: Session) -> None:
    svc, cid, now = start(session)
    svc.act(cid, Action.APPROVE, CHC, now)
    report = svc.sweep(now + 2 * H)
    assert report.invalidated == [] and svc.store.get(cid).state is CaseState.APPROVED


# ------------------------------------------------------- the watchdog (FR-EXE-03, FR-APR-06)
def overdue_notes(svc: CaseService, cid: str) -> list[int]:
    return [
        int(e.payload["level"])
        for e in svc.store.events(cid)
        if e.action is Action.ANNOTATE and e.payload.get("kind") == "overdue"
    ]


def test_every_waiting_state_has_a_named_wait_and_a_deadline(session: Session) -> None:
    svc, cid, now = start(session)
    case = svc.store.get(cid)
    d = deadline_for(case, svc.store.events(cid), POLICY)
    assert d is not None and d.kind is WaitKind.APPROVAL and d.role is Role.CHC_MEDICAL_OFFICER
    hours = POLICY.service_levels.approval_hours[case.urgency]  # type: ignore[index]
    assert d.due_at == now + timedelta(hours=hours)


def test_nothing_happens_before_the_deadline(session: Session) -> None:
    svc, cid, _now = start(session)
    d = deadline_for(svc.store.get(cid), svc.store.events(cid), POLICY)
    assert d is not None
    report = svc.sweep(d.due_at)  # exactly on the deadline is still on time
    assert report.reminded == [] and overdue_notes(svc, cid) == []


def test_reminders_escalate_once_per_level_and_never_decide(session: Session) -> None:
    svc, cid, _now = start(session)
    due = deadline_for(svc.store.get(cid), svc.store.events(cid), POLICY).due_at  # type: ignore[union-attr]
    step = timedelta(hours=POLICY.service_levels.reminder_interval_hours)
    before = svc.store.get(cid)

    assert svc.sweep(due + H).reminded == [(cid, 1)]
    assert svc.sweep(due + 2 * H).reminded == []  # idempotent inside a level
    assert svc.sweep(due + step + H).reminded == [(cid, 2)]
    assert svc.sweep(due + 2 * step + H).reminded == [(cid, 3)]
    assert svc.sweep(due + 40 * step).reminded == []  # capped: no endless noise
    assert overdue_notes(svc, cid) == [1, 2, 3] and MAX_LEVEL == 3

    after = svc.store.get(cid)
    assert after.state is before.state is CaseState.AWAITING_APPROVAL  # it never decides
    assert after.approved_by is None
    for e in svc.store.events(cid):
        if e.action in HUMAN_ONLY_ACTIONS:
            assert e.actor.kind is ActorKind.HUMAN
    assert svc.store.projection_matches_history(cid)


def test_reminders_reach_the_right_people_in_chat(session: Session) -> None:
    svc, cid, _now = start(session, chat=True)
    due = deadline_for(svc.store.get(cid), svc.store.events(cid), POLICY).due_at  # type: ignore[union-attr]
    step = timedelta(hours=POLICY.service_levels.reminder_interval_hours)
    svc.sweep(due + H)
    svc.sweep(due + step + H)
    chat = ChatStore(session)
    mo = chat.for_user(Role.CHC_MEDICAL_OFFICER, "chc-01")
    reminders = [m for m in mo if m.template_id == "reminder"]
    assert reminders and reminders[0].status is MessageStatus.INFO
    assert "approval decision" in reminders[0].text_en and "मंज़ूरी" in reminders[0].text_hi
    alerts = [
        m for m in chat.for_user(Role.DISTRICT_OFFICER, None) if m.template_id == "overdue-alert"
    ]
    assert len(alerts) == 1  # from the second level
    # the approval question stays answerable: a reminder must not void it
    asked = [m for m in mo if m.template_id == "approve-plan"]
    assert asked and asked[0].status is MessageStatus.OPEN


def test_a_late_delivery_raises_an_exception_but_is_never_declared_lost_by_the_system(
    session: Session,
) -> None:
    svc, cid, now = start(session)
    to_dispatched(svc, cid, now)
    svc.act(cid, Action.MARK_IN_TRANSIT, CHC, now + 2 * H)
    case = svc.store.get(cid)
    assert case.eta is not None
    assert svc.sweep(case.eta).reminded == []  # not late yet
    grace = timedelta(hours=POLICY.service_levels.receipt_grace_hours)
    assert svc.sweep(case.eta + grace + H).reminded == [(cid, 1)]
    note = [e for e in svc.store.events(cid) if e.payload.get("kind") == "overdue"][-1]
    assert note.payload["wait"] == "receipt" and note.payload["scope"] == "recipient"
    assert svc.store.get(cid).state is CaseState.IN_TRANSIT  # waiting for a person, loudly
    # the recipient can then declare it lost, and the case replans
    svc.act(cid, Action.TRANSIT_FAILED, PHC, case.eta + 2 * grace, reason="nothing arrived")
    assert svc.store.get(cid).state is CaseState.REPLANNING


def test_the_system_cannot_decide_in_place_of_a_person_even_if_it_tries(session: Session) -> None:
    svc, cid, now = start(session)
    with pytest.raises(NotAuthorised):
        svc.act(cid, Action.APPROVE, SYSTEM_ACTOR, now)
    svc.act(cid, Action.APPROVE, CHC, now)
    with pytest.raises(NotAuthorised):
        svc.act(cid, Action.CONFIRM_DISPATCH, SYSTEM_ACTOR, now)
    svc.act(cid, Action.CONFIRM_DISPATCH, CHC, now + H)
    svc.act(cid, Action.MARK_IN_TRANSIT, CHC, now + 2 * H)
    with pytest.raises(NotAuthorised):
        svc.act(cid, Action.CONFIRM_RECEIPT, SYSTEM_ACTOR, now + 3 * H)


def test_a_waiting_state_resets_the_clock_when_the_case_moves(session: Session) -> None:
    svc, cid, _now = start(session)
    due = deadline_for(svc.store.get(cid), svc.store.events(cid), POLICY).due_at  # type: ignore[union-attr]
    svc.sweep(due + H)
    late = due + 2 * H
    svc.act(cid, Action.APPROVE, CHC, late)  # the approver finally answers
    d = deadline_for(svc.store.get(cid), svc.store.events(cid), POLICY)
    assert d is not None and d.kind is WaitKind.DISPATCH and d.since == late and not d.overdue(late)
    assert svc.sweep(late).reminded == []  # a fresh wait, a fresh clock


def test_an_interrupted_automatic_step_is_resumed_by_the_sweep(session: Session) -> None:
    sc = build_scenario("s01-clean-transfer")
    seed_world(session, sc.world)
    session.flush()
    svc = CaseService(session, POLICY)
    case = svc.detect(sc.truth.recipient_id, sc.truth.medicine_id, sc.world.now)
    assert case is not None and case.state is CaseState.DETECTED  # a crash before `advance`
    report = svc.sweep(sc.world.now)
    assert [c for c, _ in report.advanced] == [case.case_id]
    assert svc.store.get(case.case_id).state is CaseState.AWAITING_APPROVAL


def test_one_broken_case_does_not_stop_the_sweep_and_is_reported(session: Session) -> None:
    svc, cid, now = start(session)

    class Boom(Exception):
        pass

    original = svc._sweep_case

    def failing(case, now, report):  # type: ignore[no-untyped-def]
        if case.case_id == cid:
            raise Boom("simulated")
        original(case, now, report)

    svc._sweep_case = failing  # type: ignore[method-assign]
    report = svc.sweep(now)
    assert report.checked == 1 and report.errors == [(cid, "Boom: simulated")]


# ------------------------------------------------------- escalation and reopening (FR-EXC-04)
def test_an_escalated_case_with_no_new_evidence_cannot_be_reopened(session: Session) -> None:
    svc, cid, now = start(session, "s06-no-feasible-source")
    assert svc.store.get(cid).state is CaseState.ESCALATED
    with pytest.raises(GuardFailed, match="no new verified option"):
        svc.act(cid, Action.NEW_OPTION, OFFICER, now)
    assert svc.sweep(now + H).reopened == []
    with pytest.raises(NotAuthorised):  # only the officer may ask
        svc.act(cid, Action.NEW_OPTION, CHC, now)


def test_new_stock_reopens_an_escalated_case_and_the_plan_still_needs_a_human(
    session: Session,
) -> None:
    svc, cid, now = start(session, "s06-no-feasible-source")
    sc = build_scenario("s06-no-feasible-source")
    # the warehouse reports a fresh delivery: 20,000 units on its shelf
    report_stock(session, "wh-01", sc.truth.medicine_id, now + H, quantity=20000)
    report = svc.sweep(now + 2 * H)
    assert report.reopened == [cid]
    case = svc.store.get(cid)
    assert case.state is CaseState.AWAITING_APPROVAL and case.approved_by is None
    reopen = next(e for e in svc.store.events(cid) if e.action is Action.NEW_OPTION)
    assert reopen.actor.kind is ActorKind.SYSTEM


def test_the_officer_can_ask_the_system_to_look_again_when_there_is_something_new(
    session: Session,
) -> None:
    svc, cid, now = start(session, "s06-no-feasible-source")
    sc = build_scenario("s06-no-feasible-source")
    report_stock(session, "wh-01", sc.truth.medicine_id, now + H, quantity=20000)
    svc.act(cid, Action.NEW_OPTION, OFFICER, now + 2 * H, reason="warehouse restocked")
    assert svc.advance(cid, now + 2 * H).state is CaseState.AWAITING_APPROVAL


def test_an_exhausted_planning_step_escalates_instead_of_raising(session: Session) -> None:
    """The machine used to have no edge for this; `planning` could only crash."""
    from aushadhi_relay.cases import TRANSITIONS

    assert (CaseState.PLANNING, Action.OPTIONS_EXHAUSTED) in TRANSITIONS


# ------------------------------------------------------- policy data
def test_service_levels_must_cover_every_urgency() -> None:
    from aushadhi_relay.policy import Policy

    data = POLICY.model_dump(mode="json")
    data["service_levels"]["approval_hours"].pop("low")
    with pytest.raises(ValueError, match="every urgency"):
        Policy.model_validate(data)


def test_a_more_urgent_case_waits_less() -> None:
    sl = POLICY.service_levels
    for hours in (sl.approval_hours, sl.dispatch_hours):
        ordered = [hours[u] for u in ("critical", "high", "medium", "low")]  # type: ignore[index]
        assert ordered == sorted(ordered)
