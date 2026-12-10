"""The availability view and the recurring-shortage report (M6, FR-RPT-03)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from aushadhi_relay.api import create_app
from aushadhi_relay.cases import Action, Actor, ActorKind
from aushadhi_relay.cases.reporting import build_report
from aushadhi_relay.cases.service import CaseService
from aushadhi_relay.config import Settings
from aushadhi_relay.core.availability import district_availability
from aushadhi_relay.db.inputs import load_case_inputs
from aushadhi_relay.db.session import session_scope
from aushadhi_relay.domain import Role
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import build_scenario, reset_tables, seed_world

POLICY = load_policy()
SC = build_scenario("s01-clean-transfer")
NOW = SC.world.now
R, MED = SC.truth.recipient_id, SC.truth.medicine_id
CHC = Actor(kind=ActorKind.HUMAN, id="u-chc", role=Role.CHC_MEDICAL_OFFICER, facility_id="chc-01")
H = timedelta(hours=1)


def test_availability_matches_what_the_planner_says_each_facility_can_give(
    session: Session,
) -> None:
    seed_world(session, SC.world)
    session.flush()
    inputs = load_case_inputs(session, R, MED, NOW)
    rows = {r.facility_id: r for r in district_availability(inputs, POLICY)}
    assert rows["chc-01"].transferable_qty == 900 and rows["wh-01"].transferable_qty == 3600
    assert rows[R].transferable_qty == 0 and rows[R].status in {"critical", "high", "out"}
    assert rows["wh-01"].status == "ok" and rows["wh-01"].eligibility == "eligible"
    assert next(iter(rows)) == "wh-01"  # warehouse first
    # cover is usable stock over the facility's own use; the CHC is nowhere near a shortage
    assert rows["chc-01"].cover_days is not None and rows["chc-01"].cover_days > 7


def test_a_stale_source_is_flagged_in_the_view(session: Session) -> None:
    sc = build_scenario("s03-stale-source")
    seed_world(session, sc.world)
    session.flush()
    inputs = load_case_inputs(session, sc.truth.recipient_id, sc.truth.medicine_id, sc.world.now)
    rows = {r.facility_id: r for r in district_availability(inputs, POLICY)}
    assert rows["chc-01"].eligibility == "needs_verification"
    assert "stale_reading" in rows["chc-01"].issues


def test_report_counts_a_recurring_shortage_and_how_it_went(session: Session) -> None:
    seed_world(session, SC.world)
    session.flush()
    svc = CaseService(session, POLICY)
    first = svc.advance(svc.detect(R, MED, NOW).case_id, NOW)  # type: ignore[union-attr]
    svc.act(first.case_id, Action.APPROVE, CHC, NOW + 5 * H)
    svc.act(first.case_id, Action.TRANSPORT_UNAVAILABLE, CHC, NOW + 6 * H, reason="no vehicle")
    svc.advance(first.case_id, NOW + 6 * H)
    svc.act(
        first.case_id,
        Action.REJECT,
        Actor(kind=ActorKind.HUMAN, id="u-store", role=Role.STORE_MANAGER, facility_id="wh-01"),
        NOW + 7 * H,
        reason="stock needed",
    )
    svc.advance(first.case_id, NOW + 7 * H)  # nothing left: escalated
    svc.act(
        first.case_id,
        Action.AUTHORISE_CLOSURE,
        Actor(kind=ActorKind.HUMAN, id="u-do", role=Role.DISTRICT_OFFICER),
        NOW + 8 * H,
        reason="re-indent",
    )
    later = NOW + timedelta(days=10)
    second = svc.detect(R, MED, later)
    assert second is not None and second.case_id != first.case_id

    items = [(c, svc.store.events(c.case_id)) for c in svc.store.list_cases()]
    report = build_report(items, later + H, POLICY, 90)
    assert report.total == 2 and report.live == 1 and report.closed_unresolved == 1
    assert report.rejections == 1 and report.transport_problems == 1
    assert report.median_hours_to_approval == 5.0
    (pair,) = report.recurring
    assert (pair.recipient_id, pair.medicine_id, pair.cases, pair.live) == (R, MED, 2, 1)
    assert report.by_facility == {R: 2} and report.by_medicine == {MED: 2}


def test_the_report_window_leaves_out_old_cases(session: Session) -> None:
    seed_world(session, SC.world)
    session.flush()
    svc = CaseService(session, POLICY)
    svc.detect(R, MED, NOW)
    items = [(c, svc.store.events(c.case_id)) for c in svc.store.list_cases()]
    assert build_report(items, NOW + timedelta(days=100), POLICY, 30).total == 0
    assert build_report(items, NOW + timedelta(days=100), POLICY, 120).total == 1


# ------------------------------------------------------------------ over HTTP
@pytest.fixture(scope="module")
def seeded(engine: Engine) -> Iterator[Engine]:
    with session_scope(engine) as s:
        reset_tables(s)
        seed_world(s, SC.world)
    yield engine
    with session_scope(engine) as s:
        reset_tables(s)


@pytest.fixture
def client(seeded: Engine) -> TestClient:
    with seeded.begin() as conn:
        conn.execute(text("TRUNCATE case_event, shortage_case, chat_message CASCADE"))
    return TestClient(create_app(seeded, Settings(demo_mode=True), clock=lambda: NOW))


def login(client: TestClient, user_id: str) -> dict[str, str]:
    r = client.post("/auth/login", json={"user_id": user_id})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_availability_endpoint(client: TestClient) -> None:
    assert client.get(f"/availability?medicine_id={MED}").status_code == 401
    r = client.get(f"/availability?medicine_id={MED}", headers=login(client, "u-phc-01-01"))
    assert r.status_code == 200
    rows = {x["facility_id"]: x for x in r.json()["rows"]}
    assert rows["chc-01"]["transferable_qty"] == 900
    assert client.get("/availability", headers=login(client, "u-phc-01-01")).status_code == 422
    unknown = client.get("/availability?medicine_id=nope", headers=login(client, "u-phc-01-01"))
    assert unknown.status_code == 404


def test_report_endpoint_is_for_managers_and_officers(client: TestClient) -> None:
    client.post(
        "/cases/detect",
        json={"recipient_id": R, "medicine_id": MED},
        headers=login(client, "u-phc-01-01"),
    )
    assert client.get("/reports/recurring", headers=login(client, "u-phc-01-01")).status_code == 403
    r = client.get("/reports/recurring?days=30", headers=login(client, "u-district"))
    assert r.status_code == 200 and r.json()["total"] == 1
    assert (
        client.get("/reports/recurring?days=0", headers=login(client, "u-district")).status_code
        == 422
    )
    assert (
        client.get("/reports/recurring?days=abc", headers=login(client, "u-district")).status_code
        == 422
    )
