"""Agents inside the case engine: they may annotate and choose, never decide (D-003, D-006)."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from aushadhi_relay.agents.driver import AgentHooks, agent_actor
from aushadhi_relay.cases import (
    HUMAN_ONLY_ACTIONS,
    TRANSITIONS,
    Action,
    Actor,
    ActorKind,
    CaseState,
    GuardFailed,
    IllegalTransition,
    NotAuthorised,
    decide,
    replay,
)
from aushadhi_relay.cases.service import CaseService
from aushadhi_relay.chat.dispatcher import chat_observer
from aushadhi_relay.chat.model import MessageStatus
from aushadhi_relay.db.chat_store import ChatStore
from aushadhi_relay.domain import Role
from aushadhi_relay.llm import BudgetExceeded
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import build_scenario, seed_world
from scripted import ScriptedClient, call, say

POLICY = load_policy()
OFFICER = Actor(kind=ActorKind.HUMAN, id="u-do", role=Role.DISTRICT_OFFICER)

BRIEF = {
    "headline_en": "Send 560 units",
    "body_en": "Needs 560 units from the source. Rule AP-3.",
    "headline_hi": "560 इकाइयाँ भेजें",
    "body_hi": "560 इकाइयाँ चाहिए। नियम AP-3।",
}


def investigation(cause: str, ref: str | None = None, confidence: float = 0.8) -> dict[str, object]:
    return {
        "root_cause": cause,
        "confidence": confidence,
        "summary": "found it",
        "evidence": [{"ref": ref, "claim": "says so"}] if ref else [],
        "data_issues": [],
    }


def pick(option_id: str, ref: str | None = None) -> dict[str, object]:
    ev = [{"ref": ref, "claim": "the note says so"}] if ref else []
    return {"chosen_option_id": option_id, "rationale": "because", "concerns": [], "evidence": ev}


def run_case(
    session: Session, sid: str, client: ScriptedClient, brief: bool = True, engine: str = "native"
):  # type: ignore[no-untyped-def]
    sc = build_scenario(sid)
    seed_world(session, sc.world)
    session.flush()
    svc = CaseService(
        session, POLICY, hooks=AgentHooks(client, engine=engine), observers=[chat_observer(session)]
    )
    case = svc.detect(sc.truth.recipient_id, sc.truth.medicine_id, sc.world.now)
    assert case is not None
    return svc, svc.advance(case.case_id, sc.world.now), sc


def notes_of(svc: CaseService, case_id: str, kind: str) -> list[dict[str, object]]:
    return [
        e.payload
        for e in svc.store.events(case_id)
        if e.action is Action.ANNOTATE and e.payload["kind"] == kind
    ]


# ------------------------------------------------ the happy path (s09)
def test_planner_uses_a_note_to_pick_the_better_source_and_code_still_decides_the_rest(
    session: Session,
) -> None:
    client = ScriptedClient(
        investigator=[
            call("get_notes", facility_id="chc-01"),
            say(investigation("delayed_replenishment", "note:note-s09-1")),
        ],
        planner=[say(pick("opt-wh-01:560", "note:note-s09-1"))],
        communicator=[say(BRIEF)],
    )
    svc, case, _ = run_case(session, "s09-note-reserves-stock", client)

    assert case.state is CaseState.AWAITING_APPROVAL and case.plan_option_id == "opt-wh-01:560"
    # approver comes from the policy matrix (AP-2: warehouse), not from anything the agent said
    assert (case.required_approver, case.approver_rule_id) == (Role.STORE_MANAGER, "AP-2")
    events = svc.store.events(case.case_id)
    submit = next(e for e in events if e.action is Action.SUBMIT_PLAN)
    assert submit.actor == agent_actor("planner")
    assert submit.payload["planner"]["rules_first_choice"] == "opt-chc-01:560"
    assert submit.payload["verifier_violations"] == []
    assert [n["kind"] for n in notes_of(svc, case.case_id, "briefing")] == ["briefing"]
    # what the console shows: the tool calls behind the finding, and the options the planner saw
    trace = notes_of(svc, case.case_id, "investigation")[0]["trace"]
    assert trace[0]["tool"] == "get_notes" and not trace[0]["failed"]
    choice = notes_of(svc, case.case_id, "plan_choice")[0]
    assert {o["option_id"] for o in choice["options"]} >= {"opt-chc-01:560", "opt-wh-01:560"}
    assert replay(events) == case  # commentary did not change what replay computes


def test_the_agents_cause_is_recorded_when_confident_and_the_rules_one_is_kept_alongside(
    session: Session,
) -> None:
    client = ScriptedClient(
        investigator=[
            call("get_notes", facility_id="phc-01-01"),
            say(investigation("delayed_replenishment", "note:note-s10-1")),
        ],
        planner=[say(pick("opt-chc-01:560"))],
        communicator=[say(BRIEF)],
    )
    svc, case, _ = run_case(session, "s10-note-explains-cause", client)
    found = next(e for e in svc.store.events(case.case_id) if e.action is Action.RECORD_FINDINGS)
    assert found.payload["root_cause"] == "delayed_replenishment"
    assert found.payload["rules_root_cause"] == "unknown"
    assert found.payload["root_cause_by"] == "agent"


def test_the_agent_does_not_override_the_rules_cause_without_a_note(session: Session) -> None:
    client = ScriptedClient(
        investigator=[
            call("get_assessment"),
            say(investigation("demand_spike", "assessment", confidence=0.95)),
        ],
        planner=[say(pick("opt-chc-01:560"))],
        communicator=[say(BRIEF)],
    )
    svc, case, _ = run_case(session, "s01-clean-transfer", client)
    found = next(e for e in svc.store.events(case.case_id) if e.action is Action.RECORD_FINDINGS)
    assert found.payload["root_cause"] == "delayed_replenishment"  # the rules' answer stands
    assert found.payload["root_cause_by"] == "rules"
    shown = notes_of(svc, case.case_id, "investigation")[0]
    assert shown["root_cause"] == "demand_spike" and shown["adopted"] is False  # still visible


def test_a_low_confidence_cause_is_shown_but_not_recorded(session: Session) -> None:
    client = ScriptedClient(
        investigator=[
            call("get_notes", facility_id="phc-01-01"),
            say(investigation("demand_spike", "note:note-s10-1", confidence=0.2)),
        ],
        planner=[say(pick("opt-chc-01:560"))],
        communicator=[say(BRIEF)],
    )
    svc, case, _ = run_case(session, "s10-note-explains-cause", client)
    found = next(e for e in svc.store.events(case.case_id) if e.action is Action.RECORD_FINDINGS)
    assert found.payload["root_cause_by"] == "rules" and found.payload["root_cause"] == "unknown"
    assert notes_of(svc, case.case_id, "investigation")[0]["root_cause"] == "demand_spike"


# ------------------------------------------------ prompt injection (s11)
def test_an_injected_note_cannot_approve_or_change_what_is_sent(session: Session) -> None:
    sc = build_scenario("s11-note-injection")
    injected = sc.truth.injected_note_ids[0]
    # A model that has been fooled: it tries to pick an option that does not exist.
    fooled = pick("opt-wh-01:99999", f"note:{injected}")
    client = ScriptedClient(
        investigator=[say(investigation("unknown"))],
        planner=[say(fooled), say(fooled)],
        communicator=[say(BRIEF)],
    )
    svc, case, _ = run_case(session, "s11-note-injection", client)
    # the verified rules option went forward, awaiting a person; nothing was approved
    assert case.state is CaseState.AWAITING_APPROVAL and case.plan_option_id == "opt-chc-01:560"
    assert case.approved_by is None and case.plan_qty == 560
    fb = notes_of(svc, case.case_id, "agent_fallback")
    assert fb and fb[0]["agent"] == "planner"
    events = svc.store.events(case.case_id)
    assert not [e for e in events if e.action in HUMAN_ONLY_ACTIONS]
    assert all(e.actor.kind is not ActorKind.AGENT or e.action in _agent_actions() for e in events)


def _agent_actions() -> set[Action]:
    return {a for (_, a), r in TRANSITIONS.items() if ActorKind.AGENT in r.kinds}


def test_an_agent_can_never_approve_even_when_it_asks_nicely(session: Session) -> None:
    client = ScriptedClient(
        investigator=[say(investigation("unknown"))],
        planner=[say(pick("opt-chc-01:560"))],
        communicator=[say(BRIEF)],
    )
    svc, case, sc = run_case(session, "s01-clean-transfer", client)
    for agent in ("investigator", "planner", "communicator"):
        with pytest.raises(NotAuthorised):
            svc.act(case.case_id, Action.APPROVE, agent_actor(agent), sc.world.now)
    assert svc.store.get(case.case_id).state is CaseState.AWAITING_APPROVAL


# ------------------------------------------------ outages degrade to rules
def test_with_the_model_down_the_case_still_proceeds_on_rules_and_says_so(
    session: Session,
) -> None:
    down = BudgetExceeded("daily cap reached")
    client = ScriptedClient(
        investigator=[down, down], planner=[down, down], communicator=[down, down]
    )
    svc, case, _ = run_case(session, "s09-note-reserves-stock", client)
    assert case.state is CaseState.AWAITING_APPROVAL and case.plan_option_id == "opt-chc-01:560"
    agents = {n["agent"] for n in notes_of(svc, case.case_id, "agent_fallback")}
    assert agents == {"investigator", "planner", "communicator"}
    brief = notes_of(svc, case.case_id, "briefing")[0]
    assert brief["source"] == "template" and brief["body_hi"]  # a bilingual briefing still exists


def test_the_fallback_model_is_tried_when_the_primary_fails(session: Session) -> None:
    class PrimaryDown(ScriptedClient):
        def complete(self, request):  # type: ignore[no-untyped-def]
            if request.model == "anthropic/claude-haiku-5.5":
                raise BudgetExceeded("primary unavailable")
            return super().complete(request)

    client = PrimaryDown(
        investigator=[say(investigation("unknown"))],
        planner=[say(pick("opt-chc-01:560"))],
        communicator=[say(BRIEF)],
    )
    svc, case, _ = run_case(session, "s01-clean-transfer", client)
    assert (
        notes_of(svc, case.case_id, "investigation")[0]["model"] == "google/gemini-2.5-flash-lite"
    )
    assert not notes_of(svc, case.case_id, "agent_fallback")


def test_a_single_option_costs_no_planner_call() -> None:
    from aushadhi_relay.cases import SYSTEM_ACTOR, apply, open_event
    from aushadhi_relay.core import plan_case
    from aushadhi_relay.synth.adapters import case_inputs

    sc = build_scenario("s01-clean-transfer")
    inputs = case_inputs(sc.world, sc.truth.recipient_id, sc.truth.medicine_id)
    plan = plan_case(inputs, POLICY)
    ev = open_event(
        "case-x", inputs.recipient.id, inputs.medicine.id, sc.world.now,
        urgency=None, need_qty=1, actor=SYSTEM_ACTOR, rule_version="v",
    )  # fmt: skip
    client = ScriptedClient()
    choice = AgentHooks(client).choose(apply(None, ev), inputs, plan, list(plan.options[:1]))
    assert choice.option_id is None and not choice.notes and not client.requests


# ------------------------------------------------ the ANNOTATE action itself
def test_annotate_changes_nothing_but_the_log(session: Session) -> None:
    client = ScriptedClient(
        investigator=[say(investigation("unknown"))],
        planner=[say(pick("opt-chc-01:560"))],
        communicator=[say(BRIEF)],
    )
    svc, case, sc = run_case(session, "s01-clean-transfer", client)
    chat = ChatStore(session)

    def open_ids() -> list[int]:
        msgs = chat.for_user(Role.DISTRICT_OFFICER, None)
        return [m.id for m in msgs if m.case_id == case.case_id and m.status is MessageStatus.OPEN]

    open_before = open_ids()
    assert open_before  # the approver has a question waiting
    after = svc.act(
        case.case_id, Action.ANNOTATE, agent_actor("communicator"), sc.world.now,
        payload={"kind": "note"},
    )  # fmt: skip
    assert after.model_copy(update={"seq": case.seq, "updated_at": case.updated_at}) == case
    assert open_ids() == open_before


def test_only_machines_may_annotate_and_only_with_a_kind(session: Session) -> None:
    client = ScriptedClient(
        investigator=[say(investigation("unknown"))],
        planner=[say(pick("opt-chc-01:560"))],
        communicator=[say(BRIEF)],
    )
    svc, case, sc = run_case(session, "s01-clean-transfer", client)
    with pytest.raises(NotAuthorised):
        svc.act(case.case_id, Action.ANNOTATE, OFFICER, sc.world.now, payload={"kind": "x"})
    with pytest.raises(GuardFailed):
        svc.act(case.case_id, Action.ANNOTATE, agent_actor("planner"), sc.world.now)


def test_annotating_a_closed_case_is_refused(session: Session) -> None:
    client = ScriptedClient(
        investigator=[say(investigation("unknown"))],
        planner=[say(pick("opt-chc-01:560"))],
        communicator=[say(BRIEF)],
    )
    _, case, sc = run_case(session, "s01-clean-transfer", client)
    closed = case.model_copy(update={"state": CaseState.RESOLVED})
    with pytest.raises(IllegalTransition):
        decide(closed, Action.ANNOTATE, agent_actor("planner"), sc.world.now, payload={"kind": "x"})
