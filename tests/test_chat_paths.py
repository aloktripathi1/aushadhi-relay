from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from aushadhi_relay.cases import Actor, ActorKind
from aushadhi_relay.cases.service import CaseService
from aushadhi_relay.chat.dispatcher import chat_observer
from aushadhi_relay.db.chat_store import ChatStore
from aushadhi_relay.domain import Role
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import build_scenario, seed_world


def svc_with_chat(session: Session) -> CaseService:
    return CaseService(session, load_policy(), observers=[chat_observer(session)])


def test_stale_alert_asks_the_facility_to_count_stock_in_both_languages(session: Session) -> None:
    sc = build_scenario("s07-false-alarm")
    seed_world(session, sc.world)
    session.flush()
    svc = svc_with_chat(session)
    case = svc.detect(sc.truth.recipient_id, sc.truth.medicine_id, sc.world.now)
    assert case is not None
    svc.advance(case.case_id, sc.world.now)
    (msg,) = ChatStore(session).for_user(Role.FACILITY_INCHARGE, sc.truth.recipient_id)
    assert msg.template_id == "verify-stock"
    assert [c.id for c in msg.choices] == ["confirm", "refute"]
    assert "delivery arrived after the last count" in msg.text_en
    assert "डिलीवरी" in msg.text_hi


def test_escalation_goes_to_the_district_officer_only(session: Session) -> None:
    sc = build_scenario("s06-no-feasible-source")
    seed_world(session, sc.world)
    session.flush()
    svc = svc_with_chat(session)
    case = svc.detect(sc.truth.recipient_id, sc.truth.medicine_id, sc.world.now)
    assert case is not None
    svc.advance(case.case_id, sc.world.now)
    store = ChatStore(session)
    assert store.for_user(Role.CHC_MEDICAL_OFFICER, "chc-01") == []
    (msg,) = store.for_user(Role.DISTRICT_OFFICER, None)
    assert msg.template_id == "escalated" and msg.choices[0].action.value == "authorise_closure"


def test_an_agent_actor_never_receives_or_answers_chat() -> None:
    """Chat addresses roles; machines hold no role, so no message can be addressed to them."""
    with pytest.raises(ValueError):
        Actor(kind=ActorKind.AGENT, id="a", role=Role.CHC_MEDICAL_OFFICER)
