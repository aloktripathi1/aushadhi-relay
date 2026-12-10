"""M5 over HTTP: who a case waits on, the sweep, dispatch details, transport and reopening."""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from aushadhi_relay.api import create_app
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


class Clock:
    def __init__(self) -> None:
        self.t = NOW

    def __call__(self) -> datetime:
        return self.t


@pytest.fixture
def clock() -> Clock:
    return Clock()


def make_client(seeded: Engine, clock: Clock, **settings: object) -> TestClient:
    with seeded.begin() as conn:
        conn.execute(text("TRUNCATE case_event, shortage_case, chat_message CASCADE"))
    return TestClient(create_app(seeded, Settings(demo_mode=True, **settings), clock=clock))  # type: ignore[arg-type]


@pytest.fixture
def client(seeded: Engine, clock: Clock) -> TestClient:
    return make_client(seeded, clock)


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


def act(client: TestClient, cid: str, who: str, action: str, **body: object):  # type: ignore[no-untyped-def]
    return client.post(
        f"/cases/{cid}/actions", json={"action": action, **body}, headers=login(client, who)
    )


def test_a_case_says_who_it_is_waiting_on_and_until_when(client: TestClient, clock: Clock) -> None:
    cid = open_case(client)
    chc = login(client, "u-chc-01")
    wait = client.get(f"/cases/{cid}", headers=chc).json()["waiting_on"]
    assert wait["kind"] == "approval" and wait["role"] == "chc_medical_officer"
    assert wait["overdue"] is False and wait["level"] == 0
    clock.t = NOW + timedelta(hours=30)
    wait = client.get(f"/cases/{cid}", headers=login(client, "u-chc-01")).json()["waiting_on"]
    assert wait["overdue"] is True and wait["level"] >= 1


def test_only_the_district_officer_can_run_the_sweep(client: TestClient, clock: Clock) -> None:
    open_case(client)
    clock.t = NOW + timedelta(hours=30)
    assert client.post("/sweep", headers=login(client, "u-phc-01-01")).status_code == 403
    assert client.post("/sweep").status_code == 401
    report = client.post("/sweep", headers=login(client, "u-district")).json()
    assert report["checked"] == 1 and len(report["reminded"]) == 1 and report["errors"] == []
    again = client.post("/sweep", headers=login(client, "u-district")).json()
    assert again["reminded"] == []  # idempotent


def test_a_reminder_is_visible_on_the_case_and_in_chat(client: TestClient, clock: Clock) -> None:
    cid = open_case(client)
    clock.t = NOW + timedelta(hours=30)
    client.post("/sweep", headers=login(client, "u-district"))
    chc = login(client, "u-chc-01")
    view = client.get(f"/cases/{cid}", headers=chc).json()
    assert view["insights"]["overdue"]["wait"] == "approval"
    texts = [m["template_id"] for m in client.get("/chat", headers=chc).json()]
    assert "reminder" in texts and "approve-plan" in texts
    still_open = [
        m for m in client.get("/chat", headers=chc).json() if m["template_id"] == "approve-plan"
    ]
    assert still_open[0]["status"] == "open"


def test_dispatch_details_travel_over_http(client: TestClient, clock: Clock) -> None:
    cid = open_case(client)
    assert act(client, cid, "u-chc-01", "approve").status_code == 200
    eta = (NOW + timedelta(hours=9)).isoformat()
    r = act(client, cid, "u-chc-01", "confirm_dispatch", payload={"vehicle": "UP32 1", "eta": eta})
    assert r.status_code == 200, r.text
    case = r.json()["case"]
    assert case["vehicle"] == "UP32 1" and case["dispatched_qty"] == 560
    assert case["eta"].startswith((NOW + timedelta(hours=9)).strftime("%Y-%m-%dT%H:%M"))
    bad = act(client, cid, "u-chc-01", "mark_in_transit", payload={"eta": "garbage"})
    assert bad.status_code == 200  # extra payload on another action is not interpreted


def test_a_bad_eta_is_refused_with_a_clear_message(client: TestClient) -> None:
    cid = open_case(client)
    act(client, cid, "u-chc-01", "approve")
    r = act(client, cid, "u-chc-01", "confirm_dispatch", payload={"eta": "2026-12-01T20:00:00"})
    assert r.status_code == 422 and "time zone" in r.json()["detail"]
    r = act(
        client, cid, "u-chc-01", "confirm_dispatch", payload={"eta": "2001-01-01T00:00:00+00:00"}
    )
    assert r.status_code == 422 and "past" in r.json()["detail"]


def test_transport_unavailable_over_http_replans(client: TestClient) -> None:
    cid = open_case(client)
    act(client, cid, "u-chc-01", "approve")
    assert (
        act(client, cid, "u-chc-01", "transport_unavailable").status_code == 422
    )  # needs a reason
    assert act(client, cid, "u-phc-01-01", "transport_unavailable", reason="x").status_code == 403
    r = act(client, cid, "u-chc-01", "transport_unavailable", reason="no vehicle until Friday")
    assert r.status_code == 200
    assert r.json()["case"]["state"] == "awaiting_approval"  # the next verified option
    assert r.json()["case"]["required_approver"] == "store_manager"


def test_the_officer_can_ask_to_look_again_but_only_when_something_changed(
    client: TestClient,
) -> None:
    cid = open_case(client)
    for who in ("u-chc-01", "u-wh-01"):
        act(client, cid, who, "reject", reason="no")
    r = act(client, cid, "u-district", "new_option")
    assert r.status_code == 422 and "no new verified option" in r.json()["detail"]


def test_the_background_sweep_runs_by_itself(seeded: Engine, clock: Clock) -> None:
    c = make_client(seeded, clock, sweep_interval_seconds=1)
    with c:
        cid = open_case(c)
        clock.t = NOW + timedelta(hours=30)
        deadline = time.time() + 15
        reminded = False
        while time.time() < deadline and not reminded:
            time.sleep(0.5)
            view = c.get(f"/cases/{cid}", headers=login(c, "u-chc-01")).json()
            reminded = "overdue" in view["insights"]
        assert reminded, "the timer should have recorded a reminder without anyone asking"
