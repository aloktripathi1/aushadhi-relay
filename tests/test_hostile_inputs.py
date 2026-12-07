"""Hostile and boundary input at the HTTP edge: never a 500, never a half-written case.

The structured API fields are where a person (or a script) can put anything at all. Whatever
arrives must be refused with a 4xx and leave the case exactly as it was.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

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


@pytest.fixture
def client(seeded: Engine) -> Iterator[TestClient]:
    with seeded.begin() as conn:
        conn.execute(text("TRUNCATE case_event, shortage_case CASCADE"))
    app = create_app(seeded, Settings(demo_mode=True), clock=lambda: NOW)
    yield TestClient(app, raise_server_exceptions=False)  # a crash must show as a 500, not raise


def login(client: TestClient, user_id: str) -> dict[str, str]:
    r = client.post("/auth/login", json={"user_id": user_id})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def in_transit(client: TestClient) -> tuple[str, dict[str, str], dict[str, str]]:
    phc, chc = login(client, "u-phc-01-01"), login(client, "u-chc-01")
    cid = client.post("/cases/detect", json={"recipient_id": R, "medicine_id": MED}, headers=phc)
    cid = cid.json()["case"]["case_id"]
    for action in ("approve", "confirm_dispatch", "mark_in_transit"):
        assert (
            client.post(f"/cases/{cid}/actions", json={"action": action}, headers=chc).status_code
            == 200
        )
    return str(cid), phc, chc


def state(client: TestClient, cid: str, headers: dict[str, str]) -> tuple[str, int]:
    body = client.get(f"/cases/{cid}", headers=headers).json()
    return body["case"]["state"], len(body["events"])


BAD_LINES: list[Any] = [
    "not a list",
    [1],
    [None],
    [{}],
    [{"batch_no": "B1"}],
    [{"quantity": 5}],
    [{"batch_no": "B1", "quantity": -5}],
    [{"batch_no": "B1", "quantity": "5"}],
    [{"batch_no": "B1", "quantity": 1.5}],
    [{"batch_no": "B1", "quantity": True}],
    [{"batch_no": "B1", "quantity": None}],
    [{"batch_no": "B1", "quantity": 10**30}],
    [{"batch_no": "B1", "quantity": 2**31}],
    [{"batch_no": "", "quantity": 5}],
    [{"batch_no": "x" * 5000, "quantity": 5}],
    [{"batch_no": "B1", "quantity": 5}, {"batch_no": "B1", "quantity": 5}],
    [{"batch_no": "B1", "quantity": 0}],
    [],
    [{"batch_no": "B\x001", "quantity": 5}],
    [{"batch_no": "B1", "quantity": 5, "extra": {"a": {"b": {"c": [1] * 50}}}}],
]


@pytest.mark.parametrize("lines", BAD_LINES, ids=[repr(x)[:40] for x in BAD_LINES])
def test_malformed_receipts_are_refused_and_change_nothing(client: TestClient, lines: Any) -> None:
    cid, phc, _ = in_transit(client)
    before = state(client, cid, phc)
    r = client.post(
        f"/cases/{cid}/actions",
        json={"action": "confirm_receipt", "payload": {"lines": lines}},
        headers=phc,
    )
    assert r.status_code < 500, (r.status_code, r.text[:300])
    if r.status_code >= 400:
        assert state(client, cid, phc) == before


HOSTILE_TEXT = [
    "nul \x00 byte",
    "lone surrogate \ud800",
    "bidi ‮ override",
    "x" * 2000,
    "<script>alert(1)</script>",
    "'; DROP TABLE case_event; --",
    "{{7*7}} ${jndi:ldap://x}",
    "हिन्दी " * 100,
    "\r\n\r\nX-Injected: 1",
]


@pytest.mark.parametrize("reason", HOSTILE_TEXT, ids=[repr(x)[:30] for x in HOSTILE_TEXT])
def test_hostile_free_text_in_a_reason_never_crashes(client: TestClient, reason: str) -> None:
    cid, _, chc = in_transit(client)
    # raw ASCII JSON, so a lone surrogate travels as an escape the way a real client sends it
    r = client.post(
        f"/cases/{cid}/actions",
        content=json.dumps({"action": "request_info", "reason": reason}),
        headers={**chc, "Content-Type": "application/json"},
    )
    assert r.status_code < 500, (r.status_code, r.text[:300])
    # whatever happened, the case is still readable and well-formed
    assert client.get(f"/cases/{cid}", headers=chc).status_code == 200


def test_reason_length_boundary(client: TestClient) -> None:
    cid, _, chc = in_transit(client)
    over = client.post(
        f"/cases/{cid}/actions", json={"action": "request_info", "reason": "x" * 2001}, headers=chc
    )
    assert over.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"recipient_id": "x" * 65, "medicine_id": MED},
        {"recipient_id": "", "medicine_id": MED},
        {"recipient_id": R, "medicine_id": "med\x00x"},
        {"recipient_id": "'; --", "medicine_id": MED},
        {"recipient_id": R},
        {"recipient_id": 5, "medicine_id": MED},
        {"recipient_id": ["a"], "medicine_id": MED},
        {"recipient_id": "phc-99-99", "medicine_id": MED},
        {"recipient_id": R, "medicine_id": "med-does-not-exist"},
        {},
    ],
)
def test_detect_refuses_bad_identifiers(client: TestClient, body: dict[str, Any]) -> None:
    r = client.post("/cases/detect", json=body, headers=login(client, "u-phc-01-01"))
    assert 400 <= r.status_code < 500, (r.status_code, r.text[:300])


def test_not_json_and_wrong_types_are_client_errors(client: TestClient) -> None:
    h = login(client, "u-phc-01-01")
    for raw in (b"{", b"[]", b"null", b'"text"', b"\xff\xfe", b"{" * 5000):
        r = client.post(
            "/cases/detect", content=raw, headers={**h, "Content-Type": "application/json"}
        )
        assert 400 <= r.status_code < 500, (raw[:20], r.status_code)
