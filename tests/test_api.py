from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from aushadhi_relay.api import create_app
from aushadhi_relay.auth import InvalidToken, issue_token, verify_token
from aushadhi_relay.config import Settings
from aushadhi_relay.db.session import session_scope
from aushadhi_relay.synth import build_scenario, reset_tables, seed_world

SC = build_scenario("s01-clean-transfer")
NOW = SC.world.now
R, MED = SC.truth.recipient_id, SC.truth.medicine_id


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
        conn.execute(text("TRUNCATE case_event, shortage_case CASCADE"))
    app = create_app(seeded, Settings(demo_mode=True), clock=lambda: NOW)
    yield TestClient(app)


def login(client: TestClient, user_id: str) -> dict[str, str]:
    r = client.post("/auth/login", json={"user_id": user_id})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def open_case(client: TestClient) -> str:
    r = client.post(
        "/cases/detect",
        json={"recipient_id": R, "medicine_id": MED},
        headers=login(client, "u-phc-01-01"),
    )
    assert r.status_code == 200, r.text
    return str(r.json()["case"]["case_id"])


# ------------------------------------------------ tokens
def test_tokens_roundtrip_and_reject_tampering_and_expiry() -> None:
    secret = b"k" * 16
    tok = issue_token(secret, "u-1", NOW, timedelta(minutes=5))
    assert verify_token(secret, tok, NOW) == "u-1"
    with pytest.raises(InvalidToken):
        verify_token(secret, tok.replace("u-1", "u-2"), NOW)  # swapped identity
    with pytest.raises(InvalidToken):
        verify_token(b"other-secret-xx", tok, NOW)
    with pytest.raises(InvalidToken, match="expired"):
        verify_token(secret, tok, NOW + timedelta(minutes=6))
    with pytest.raises(InvalidToken):
        verify_token(secret, "garbage", NOW)


# ------------------------------------------------ sign-in
def test_health_is_open_and_says_everything_is_synthetic(client: TestClient) -> None:
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["data"] == "synthetic"
    assert body["policy"]["provenance"] == "synthetic"
    assert body["agents"]["enabled"] is False and body["agents"]["models"] == []  # off by default


def test_endpoints_need_a_valid_session(client: TestClient) -> None:
    assert client.get("/cases").status_code == 401
    assert client.get("/cases", headers={"Authorization": "Bearer nonsense"}).status_code == 401
    assert client.post("/auth/login", json={"user_id": "nobody"}).status_code == 401


def test_outside_demo_mode_a_password_is_required() -> None:
    from sqlalchemy import create_engine

    s = Settings(demo_mode=False, secret_key="s" * 32, demo_password="pw-123")  # type: ignore[arg-type]
    c = TestClient(
        create_app(create_engine("postgresql+psycopg://x@localhost/none"), s, clock=lambda: NOW)
    )
    assert c.post("/auth/login", json={"user_id": "u-district"}).status_code == 401
    assert (
        c.post("/auth/login", json={"user_id": "u-district", "password": "no"}).status_code == 401
    )
    assert (
        c.post("/auth/login", json={"user_id": "u-district", "password": "pw-123"}).status_code
        == 200
    )
    assert c.get("/auth/personas").status_code == 404  # one-click personas only in demo mode
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(
            create_engine("postgresql+psycopg://x@localhost/none"), Settings(demo_mode=False)
        )


# ------------------------------------------------ the full workflow over HTTP
def test_full_case_lifecycle_over_http(client: TestClient) -> None:
    cid = open_case(client)
    chc, phc, store = (login(client, u) for u in ("u-chc-01", "u-phc-01-01", "u-wh-01"))

    detail = client.get(f"/cases/{cid}", headers=chc).json()
    assert detail["case"]["state"] == "awaiting_approval"
    assert detail["my_actions"] == ["approve", "reject", "modify", "request_info"]
    assert detail["plan"]["approver_rule_id"] == "AP-3" and detail["plan"]["lines"]

    # the right people see it in their inbox; the wrong ones do not
    assert [v["case"]["case_id"] for v in client.get("/inbox", headers=chc).json()] == [cid]
    assert client.get("/inbox", headers=phc).json() == []
    assert client.get("/inbox", headers=store).json() == []

    deny = client.post(f"/cases/{cid}/actions", json={"action": "approve"}, headers=phc)
    assert deny.status_code == 403
    assert (
        client.post(f"/cases/{cid}/actions", json={"action": "approve"}, headers=store).status_code
        == 403
    )

    for action, who in (("approve", chc), ("confirm_dispatch", chc), ("mark_in_transit", chc)):
        r = client.post(f"/cases/{cid}/actions", json={"action": action}, headers=who)
        assert r.status_code == 200, r.text
    assert [v["case"]["case_id"] for v in client.get("/inbox", headers=phc).json()] == [cid]

    # what the recipient reports is what the plan named; anything else waits for an officer
    on_plan = [
        {"batch_no": ln["batch_no"], "quantity": ln["quantity"]} for ln in detail["plan"]["lines"]
    ]
    r = client.post(
        f"/cases/{cid}/actions",
        headers=phc,
        json={
            "action": "confirm_receipt",
            "payload": {"lines": on_plan},
        },
    )
    assert r.status_code == 200, r.text
    final = r.json()
    assert final["case"]["state"] == "resolved" and final["case"]["received_qty"] == 560
    events = final["events"]
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    approve = next(e for e in events if e["action"] == "approve")
    assert approve["actor"]["id"] == "u-chc-01"  # attributed to the authenticated person


def test_error_codes_are_meaningful(client: TestClient) -> None:
    cid = open_case(client)
    chc = login(client, "u-chc-01")
    assert client.get("/cases/case-nope", headers=chc).status_code == 404
    # illegal for the current state
    r = client.post(f"/cases/{cid}/actions", json={"action": "confirm_dispatch"}, headers=chc)
    assert r.status_code == 409
    # reasons are mandatory when turning a plan down
    r = client.post(f"/cases/{cid}/actions", json={"action": "reject"}, headers=chc)
    assert r.status_code == 422 and "reason" in r.json()["detail"]
    # two rejections exhaust the options and escalate the case
    store = login(client, "u-wh-01")
    for who, reason in ((chc, "no"), (store, "no")):
        client.post(
            f"/cases/{cid}/actions", json={"action": "reject", "reason": reason}, headers=who
        )
    state = client.get(f"/cases/{cid}", headers=chc).json()["case"]["state"]
    assert state == "escalated"
    r = client.post(
        f"/cases/{cid}/actions", json={"action": "new_option"}, headers=login(client, "u-district")
    )
    # the officer may ask the system to look again, but nothing new exists yet (D-048)
    assert r.status_code == 422 and "no new verified option" in r.json()["detail"]
    # a malformed receipt is refused (state check first)
    r = client.post(
        f"/cases/{cid}/actions",
        headers=chc,
        json={"action": "confirm_receipt", "payload": {"lines": "x"}},
    )
    assert r.status_code in (409, 422)


def test_rejection_over_http_replans_to_the_warehouse_option(client: TestClient) -> None:
    cid = open_case(client)
    chc, store = login(client, "u-chc-01"), login(client, "u-wh-01")
    r = client.post(
        f"/cases/{cid}/actions",
        headers=chc,
        json={"action": "reject", "reason": "reserved for outreach camp"},
    )
    assert r.status_code == 200
    case = r.json()["case"]
    assert case["state"] == "awaiting_approval" and case["required_approver"] == "store_manager"
    assert [v["case"]["case_id"] for v in client.get("/inbox", headers=store).json()] == [cid]
    assert client.get("/inbox", headers=chc).json() == []  # no longer theirs to decide


def test_a_facility_can_only_report_its_own_shortage(client: TestClient) -> None:
    r = client.post(
        "/cases/detect",
        json={"recipient_id": R, "medicine_id": MED},
        headers=login(client, "u-chc-01"),
    )
    assert r.status_code == 403
    r = client.post(
        "/cases/detect",
        json={"recipient_id": R, "medicine_id": MED},
        headers=login(client, "u-district"),
    )
    assert r.status_code == 200


def test_there_is_no_way_to_act_as_someone_else(client: TestClient) -> None:
    """The acting identity is the token's; request bodies cannot name an actor."""
    cid = open_case(client)
    phc = login(client, "u-phc-01-01")
    r = client.post(
        f"/cases/{cid}/actions",
        headers=phc,
        json={
            "action": "approve",
            "actor": {"kind": "human", "id": "u-chc-01", "role": "district_officer"},
        },
    )
    assert r.status_code == 403  # extra fields are ignored; the PHC token is what counts
    assert client.get(f"/cases/{cid}", headers=phc).json()["case"]["state"] == "awaiting_approval"


def test_detect_reports_when_there_is_no_shortage(client: TestClient) -> None:
    r = client.post(
        "/cases/detect",
        json={"recipient_id": "chc-01", "medicine_id": MED},
        headers=login(client, "u-district"),
    )
    assert r.status_code == 200 and r.json()["case"] is None


def test_lists_for_forms(client: TestClient) -> None:
    h = login(client, "u-district")
    assert any(f["id"] == R for f in client.get("/facilities", headers=h).json())
    assert any(m["id"] == MED for m in client.get("/medicines", headers=h).json())
    assert {p["role"] for p in client.get("/auth/personas").json()} == {
        "facility_incharge",
        "chc_medical_officer",
        "store_manager",
        "district_officer",
    }
    assert datetime.now(UTC).year >= 2026


def test_stats_and_usage_are_readable_and_need_sign_in(client: TestClient) -> None:
    assert client.get("/stats").status_code == 401
    cid = open_case(client)
    officer = login(client, "u-district")
    stats = client.get("/stats", headers=officer).json()
    assert (
        stats["cases"] == 1 and stats["live"] == 1 and stats["by_state"]["awaiting_approval"] == 1
    )
    assert set(stats["ai"]) == {"calls", "cost_usd", "replayed", "failed"}
    body = client.get(f"/cases/{cid}", headers=officer).json()
    assert set(body["usage"]) == {"calls", "tokens", "cost_usd", "replayed"}
    listed = client.get("/cases", headers=officer).json()
    assert listed[0]["usage"] == {}  # the list stays cheap: usage only on the detail view


# ------------------------------------------------ the web console
def test_console_is_served_and_never_uses_innerhtml(client: TestClient) -> None:
    from pathlib import Path

    assert client.get("/", follow_redirects=False).status_code in (302, 307)
    page = client.get("/ui/")
    assert page.status_code == 200 and "Aushadhi Relay" in page.text
    js = client.get("/ui/app.js")
    assert js.status_code == 200
    src = Path(__file__).resolve().parent.parent / "src/aushadhi_relay/web/static/app.js"
    # Record text is data, not markup: the console must build the DOM with textContent only.
    assert "innerHTML" not in src.read_text() and "insertAdjacentHTML" not in src.read_text()


# ------------------------------------------------ agents are optional and fail safe
def test_with_agents_on_but_no_recordings_the_case_runs_on_rules_and_says_so(
    seeded: Engine, tmp_path: Path
) -> None:
    with seeded.begin() as conn:
        conn.execute(text("TRUNCATE case_event, shortage_case, llm_call CASCADE"))
    settings = Settings(
        demo_mode=True, agents_enabled=True, llm_mode="replay", cassette_dir=str(tmp_path)
    )
    client = TestClient(create_app(seeded, settings, clock=lambda: NOW))
    cid = open_case(client)
    officer = login(client, "u-district")
    body = client.get(f"/cases/{cid}", headers=officer).json()
    assert body["case"]["state"] == "awaiting_approval" and body["plan"]["total_qty"] == 560
    assert {"agent_fallback", "briefing"} <= set(body["insights"])
    assert body["insights"]["briefing"]["source"] == "template"
    assert body["insights"]["briefing"]["body_hi"]  # bilingual even without the model
    with seeded.connect() as conn:  # every attempted call is on the ledger, at zero cost
        cost = conn.execute(text("SELECT coalesce(sum(cost_usd), 0) FROM llm_call")).scalar_one()
    assert cost == 0
