from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from aushadhi_relay.api import create_app
from aushadhi_relay.chat.templates import TEMPLATES, lint_templates, render
from aushadhi_relay.config import Settings
from aushadhi_relay.db.session import session_scope
from aushadhi_relay.synth import build_scenario, reset_tables, seed_world

SC = build_scenario("s01-clean-transfer")
NOW = SC.world.now
R, MED = SC.truth.recipient_id, SC.truth.medicine_id
DEVANAGARI = re.compile(r"[ऀ-ॿ]")


# ------------------------------------------------ templates
def test_every_template_has_both_languages_with_the_same_facts() -> None:
    assert lint_templates() == []
    assert {"verify-stock", "approve-plan", "confirm-receipt"} <= set(TEMPLATES)


def test_rendering_refuses_to_print_a_blank_instead_of_a_fact() -> None:
    with pytest.raises(KeyError):
        render("case-resolved", qty=5, medicine="X")  # facility missing


def test_rendering_inserts_facts_in_both_languages() -> None:
    en, hi = render("case-resolved", qty=560, medicine="Amoxicillin", facility="PHC 1")
    assert "560" in en and "560" in hi and "PHC 1" in hi and DEVANAGARI.search(hi)


# ------------------------------------------------ the case driven entirely from chat
@pytest.fixture(scope="module")
def seeded(engine: Engine) -> Iterator[Engine]:
    with session_scope(engine) as s:
        reset_tables(s)
        seed_world(s, SC.world)
    yield engine
    with session_scope(engine) as s:
        reset_tables(s)


@pytest.fixture
def client(seeded: Engine) -> Iterator[TestClient]:
    with seeded.begin() as conn:
        conn.execute(text("TRUNCATE chat_message, case_event, shortage_case CASCADE"))
    yield TestClient(create_app(seeded, Settings(demo_mode=True), clock=lambda: NOW))


def login(client: TestClient, user: str) -> dict[str, str]:
    r = client.post("/auth/login", json={"user_id": user})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def inbox(client: TestClient, user: str, *, status: str = "open") -> list[dict]:  # type: ignore[type-arg]
    msgs = client.get("/chat", headers=login(client, user)).json()
    return [m for m in msgs if m["status"] == status]


def reply(client: TestClient, user: str, msg: dict, choice: str, **kw: object):  # type: ignore[no-untyped-def, type-arg]
    return client.post(
        f"/chat/{msg['id']}/reply", json={"choice": choice, **kw}, headers=login(client, user)
    )


def report(client: TestClient) -> str:
    r = client.post(
        "/cases/detect",
        json={"recipient_id": R, "medicine_id": MED},
        headers=login(client, "u-phc-01-01"),
    )
    return str(r.json()["case"]["case_id"])


def test_a_whole_case_can_be_run_from_field_chat_alone(client: TestClient) -> None:
    report(client)

    (ask,) = inbox(client, "u-chc-01")
    assert ask["template_id"] == "approve-plan" and ask["to_facility_id"] == "chc-01"
    assert "560" in ask["text_en"] and DEVANAGARI.search(ask["text_hi"]) and "560" in ask["text_hi"]
    assert [c["id"] for c in ask["choices"]] == [
        "approve",
        "reject-needed",
        "reject-cannot",
        "more-info",
    ]
    assert inbox(client, "u-phc-01-01") == [] and inbox(client, "u-wh-01") == []  # not theirs

    wrong = reply(client, "u-phc-01-01", ask, "approve")  # not addressed to the PHC
    assert wrong.status_code == 403
    assert inbox(client, "u-chc-01")[0]["id"] == ask["id"]  # still waiting

    assert reply(client, "u-chc-01", ask, "approve").status_code == 200
    answered = [m for m in inbox(client, "u-chc-01", status="answered")]
    assert answered[0]["answered_by"] == "u-chc-01" and answered[0]["answer_choice"] == "approve"
    assert reply(client, "u-chc-01", ask, "approve").status_code == 409  # cannot answer twice

    (dispatch,) = inbox(client, "u-chc-01")
    assert dispatch["template_id"] == "dispatch-stock"
    reply(client, "u-chc-01", dispatch, "dispatched")
    (left,) = inbox(client, "u-chc-01")
    reply(client, "u-chc-01", left, "left")

    (recv,) = inbox(client, "u-phc-01-01")
    assert recv["template_id"] == "confirm-receipt"
    missing = reply(client, "u-phc-01-01", recv, "received-less")
    assert missing.status_code == 422  # a number is required
    short = reply(client, "u-phc-01-01", recv, "received-less", quantity=400)
    assert short.status_code == 200
    assert short.json()["case"]["state"] == "awaiting_approval"  # short receipt replanned

    # 400 of 560 arrived and are credited: the new plan asks only for the remaining 160 (D-048)
    (ask2,) = inbox(client, "u-chc-01")
    assert ask2["template_id"] == "approve-plan" and "160 units" in ask2["text_en"]
    for step, who in (("approve", "u-chc-01"), ("dispatched", "u-chc-01"), ("left", "u-chc-01")):
        (m,) = inbox(client, who)
        assert reply(client, who, m, step).status_code == 200, step
    (recv2,) = inbox(client, "u-phc-01-01")
    final = reply(client, "u-phc-01-01", recv2, "received-full")
    assert final.json()["case"]["state"] == "resolved"
    assert final.json()["case"]["received_qty"] == 160
    assert final.json()["case"]["credited_qty"] == 400

    (done,) = inbox(client, "u-phc-01-01", status="info")
    assert done["template_id"] == "case-resolved" and done["choices"] == []
    events = final.json()["events"]
    assert all(e["actor"]["kind"] == "human" for e in events if e["action"] == "approve")
    assert any(
        "Field Chat" in e["reason"] for e in events
    )  # the audit trail says how it was decided


def test_a_question_goes_stale_when_the_case_moves_on_without_it(client: TestClient) -> None:
    cid = report(client)
    (ask,) = inbox(client, "u-chc-01")
    # the approver rejects through the console instead; the chat question is now void
    r = client.post(
        f"/cases/{cid}/actions",
        headers=login(client, "u-chc-01"),
        json={"action": "reject", "reason": "camp needs it"},
    )
    assert r.status_code == 200
    assert (
        client.get("/chat", headers=login(client, "u-chc-01")).json()[0]["status"] == "superseded"
    )
    late = reply(client, "u-chc-01", ask, "approve")
    assert late.status_code == 409 and "superseded" in late.json()["detail"]
    assert (
        client.get(f"/cases/{cid}", headers=login(client, "u-chc-01")).json()["case"][
            "required_approver"
        ]
        == "store_manager"
    )


def test_rejecting_by_chat_records_the_canned_reason(client: TestClient) -> None:
    cid = report(client)
    (ask,) = inbox(client, "u-chc-01")
    assert reply(client, "u-chc-01", ask, "reject-needed").status_code == 200
    detail = client.get(f"/cases/{cid}", headers=login(client, "u-chc-01")).json()
    rejection = next(e for e in detail["events"] if e["action"] == "reject")
    assert "stock is needed at the source" in rejection["reason"]


def test_unknown_choice_and_unknown_message(client: TestClient) -> None:
    report(client)
    (ask,) = inbox(client, "u-chc-01")
    assert reply(client, "u-chc-01", ask, "do-something-else").status_code == 422
    assert (
        client.post(
            "/chat/999999/reply", json={"choice": "x"}, headers=login(client, "u-chc-01")
        ).status_code
        == 404
    )


def test_district_officer_sees_every_question(client: TestClient) -> None:
    report(client)
    assert [m["template_id"] for m in inbox(client, "u-district")] == ["approve-plan"]
