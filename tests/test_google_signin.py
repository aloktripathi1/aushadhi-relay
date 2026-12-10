"""Google sign-in and the allow-list (D-051), against a fake Google. No network, no real key."""

from __future__ import annotations

import base64
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, text

from aushadhi_relay.api import create_app
from aushadhi_relay.auth import google as g
from aushadhi_relay.config import Settings
from aushadhi_relay.db.session import session_scope
from aushadhi_relay.synth import build_scenario, reset_tables, seed_world

SC = build_scenario("s01-clean-transfer")
NOW = SC.world.now
BASE = "https://relay.example.org"
CLIENT_ID = "test-client.apps.googleusercontent.com"
BOSS = "boss@example.org"
FACILITY = SC.truth.recipient_id


def _jwt(claims: dict[str, object]) -> str:
    def b(x: bytes) -> str:
        return base64.urlsafe_b64encode(x).decode().rstrip("=")

    return ".".join([b(b'{"alg":"RS256"}'), b(json.dumps(claims).encode()), "sig"])


class FakeGoogle:
    """Answers the token endpoint with whatever the test says the signed-in person is."""

    def __init__(self) -> None:
        self.email = BOSS
        self.verified: object = True
        self.name = "Asha Boss"
        self.status = 200
        self.override: dict[str, object] = {}
        self.nonce = ""
        self.calls: list[dict[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.calls.append(form)
        if self.status != 200:
            return httpx.Response(self.status, json={"error": "invalid_grant"})
        claims: dict[str, object] = {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "exp": int(NOW.timestamp()) + 600,
            "nonce": self.nonce,
            "email": self.email,
            "email_verified": self.verified,
            "name": self.name,
        } | self.override
        return httpx.Response(200, json={"id_token": _jwt(claims)})


@pytest.fixture(scope="module")
def seeded(engine: Engine) -> Iterator[Engine]:
    with session_scope(engine) as s:
        reset_tables(s)
        seed_world(s, SC.world)
    yield engine
    with session_scope(engine) as s:
        reset_tables(s)


@pytest.fixture
def fake() -> FakeGoogle:
    return FakeGoogle()


@pytest.fixture
def client(seeded: Engine, fake: FakeGoogle) -> Iterator[TestClient]:
    with seeded.begin() as conn:
        conn.execute(text("TRUNCATE access_grant, case_event, shortage_case CASCADE"))
    settings = Settings(
        demo_mode=False,
        secret_key=SecretStr("k" * 40),
        google_client_id=CLIENT_ID,
        google_client_secret=SecretStr("s3cret-from-google"),
        public_base_url=BASE,
        bootstrap_admin_emails=BOSS,
    )
    app = create_app(
        seeded,
        settings,
        clock=lambda: NOW,
        http=lambda: httpx.Client(transport=httpx.MockTransport(fake)),
    )
    yield TestClient(app, base_url=BASE, follow_redirects=False)


def sign_in(client: TestClient, fake: FakeGoogle) -> str:
    """Run the whole browser flow; return the fragment Google's callback lands on."""
    start = client.get("/auth/google/start")
    assert start.status_code == 303
    q = parse_qs(urlparse(start.headers["location"]).query)
    fake.nonce = q["nonce"][0]
    back = client.get("/auth/google/callback", params={"code": "one-time", "state": q["state"][0]})
    assert back.status_code == 303
    return urlparse(back.headers["location"]).fragment


def token_of(fragment: str) -> str:
    assert fragment.startswith("token="), fragment
    return fragment.removeprefix("token=")


def auth(fragment: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token_of(fragment)}"}


def test_the_start_redirect_asks_google_the_right_questions(client: TestClient) -> None:
    r = client.get("/auth/google/start")
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert r.headers["location"].startswith(g.AUTH_URL)
    assert q["client_id"] == [CLIENT_ID]
    assert q["redirect_uri"] == [BASE + "/auth/google/callback"]
    assert q["response_type"] == ["code"] and q["scope"] == ["openid email profile"]
    assert q["code_challenge_method"] == ["S256"] and q["code_challenge"][0]
    assert q["state"][0] and q["nonce"][0]
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie


def test_the_bootstrap_admin_signs_in_as_a_district_officer(
    client: TestClient, fake: FakeGoogle
) -> None:
    fragment = sign_in(client, fake)
    me = client.get("/auth/me", headers=auth(fragment))
    assert me.status_code == 200
    assert me.json()["role"] == "district_officer" and me.json()["id"].startswith("g-")
    sent = fake.calls[0]  # PKCE verifier and our secret went to Google, never to the browser
    assert sent["code_verifier"] and sent["client_secret"] == "s3cret-from-google"
    assert "s3cret-from-google" not in fragment


def test_a_google_account_with_no_grant_gets_nothing(client: TestClient, fake: FakeGoogle) -> None:
    fake.email = "stranger@example.org"
    assert sign_in(client, fake) == "auth_error=not_granted"


@pytest.mark.parametrize(
    ("what", "code"),
    [
        ({"email_verified": False}, "email_unverified"),
        ({"email_verified": "true"}, "email_unverified"),
        ({"aud": "someone-else"}, "bad_audience"),
        ({"iss": "https://evil.example"}, "bad_issuer"),
        ({"exp": 1}, "token_expired"),
        ({"nonce": "replayed"}, "bad_nonce"),
    ],
)
def test_bad_id_token_claims_are_refused(
    client: TestClient, fake: FakeGoogle, what: dict[str, object], code: str
) -> None:
    fake.override = what
    start = client.get("/auth/google/start")
    q = parse_qs(urlparse(start.headers["location"]).query)
    fake.nonce = q["nonce"][0]
    back = client.get("/auth/google/callback", params={"code": "c", "state": q["state"][0]})
    assert urlparse(back.headers["location"]).fragment == f"auth_error={code}"


def test_a_callback_without_our_cookie_or_with_a_wrong_state_is_refused(
    client: TestClient, fake: FakeGoogle
) -> None:
    other = TestClient(client.app, base_url=BASE, follow_redirects=False)  # a different browser
    start = client.get("/auth/google/start")
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    stolen = other.get("/auth/google/callback", params={"code": "c", "state": state})
    assert urlparse(stolen.headers["location"]).fragment == "auth_error=flow_missing"
    forged = client.get("/auth/google/callback", params={"code": "c", "state": "forged"})
    assert urlparse(forged.headers["location"]).fragment == "auth_error=state_mismatch"
    assert not fake.calls  # Google was never asked


def test_denying_consent_or_a_rejected_code_is_a_clean_error(
    client: TestClient, fake: FakeGoogle
) -> None:
    denied = client.get("/auth/google/callback", params={"error": "access_denied"})
    assert urlparse(denied.headers["location"]).fragment == "auth_error=google_denied"
    fake.status = 400
    assert sign_in(client, fake) == "auth_error=code_rejected"


def test_an_expired_flow_cookie_is_refused() -> None:
    flow = g.new_flow()
    sealed = g.seal_flow(b"k" * 40, flow, NOW)
    with pytest.raises(g.GoogleSignInError) as err:
        g.open_flow(b"k" * 40, sealed, NOW + timedelta(seconds=g.FLOW_SECONDS + 1))
    assert err.value.code == "flow_expired"
    with pytest.raises(g.GoogleSignInError):
        g.open_flow(b"other-secret", sealed, NOW)


def test_only_a_district_officer_manages_access_and_roles_come_from_the_list(
    client: TestClient, fake: FakeGoogle
) -> None:
    boss = auth(sign_in(client, fake))
    body = {
        "email": "Nurse@Example.org",
        "name": "Sunita",
        "role": "facility_incharge",
        "facility_id": FACILITY,
    }
    added = client.put("/admin/access", json=body, headers=boss)
    assert added.status_code == 200, added.text
    assert added.json()["email"] == "nurse@example.org"
    assert [x["email"] for x in client.get("/admin/access", headers=boss).json()] == [
        BOSS,
        "nurse@example.org",
    ]

    fake.email, fake.name = "nurse@example.org", "Sunita"
    nurse = auth(sign_in(client, fake))
    assert client.get("/auth/me", headers=nurse).json()["role"] == "facility_incharge"
    assert client.get("/admin/access", headers=nurse).status_code == 403
    assert client.put("/admin/access", json=body, headers=nurse).status_code == 403

    # switching her off ends her session on the very next request
    gid = added.json()["id"]
    assert client.delete(f"/admin/access/{gid}", headers=boss).json()["active"] is False
    assert client.get("/auth/me", headers=nurse).status_code == 401
    assert sign_in(client, fake) == "auth_error=not_granted"


def test_the_grant_rules_hold(client: TestClient, fake: FakeGoogle) -> None:
    boss = auth(sign_in(client, fake))
    no_facility = {"email": "a@example.org", "role": "store_manager"}
    assert client.put("/admin/access", json=no_facility, headers=boss).status_code == 422
    bad_facility = {"email": "a@example.org", "role": "store_manager", "facility_id": "nope"}
    assert client.put("/admin/access", json=bad_facility, headers=boss).status_code == 422
    assert (
        client.put(
            "/admin/access", json={"email": "x", "role": "district_officer"}, headers=boss
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/admin/access", json={"email": "a@b.org", "role": "root"}, headers=boss
        ).status_code
        == 422
    )
    me = client.get("/auth/me", headers=boss).json()["id"]
    last = client.delete(f"/admin/access/{me}", headers=boss)
    assert last.status_code == 422 and "at least one" in last.text  # cannot lock everyone out


def test_the_shared_password_login_is_gone_when_google_is_on(client: TestClient) -> None:
    r = client.post("/auth/login", json={"user_id": "u-district", "password": "x" * 14})
    assert r.status_code == 404
    assert client.get("/auth/config").json() == {"demo": False, "google": True, "password": False}


def test_an_agent_style_or_unsigned_caller_is_not_let_in(client: TestClient) -> None:
    assert client.get("/admin/access").status_code == 401
    assert (
        client.get("/auth/me", headers={"Authorization": "Bearer g-abc.1.sig"}).status_code == 401
    )


def test_production_refuses_half_configured_google_or_no_first_admin() -> None:
    base = {
        "environment": "production",
        "secret_key": SecretStr("k" * 40),
        "database_url": "postgresql+psycopg://app:long-random-pw@db/app",
        "demo_mode": False,
        "rate_limit_enabled": True,
        "log_format": "json",
    }
    assert Settings(**base, google_client_id="x").production_problems()
    full = {
        "google_client_id": "x",
        "google_client_secret": SecretStr("y"),
        "public_base_url": "http://plain.example",
        "bootstrap_admin_emails": BOSS,
    }
    assert any("https" in p for p in Settings(**base, **full).production_problems())
    ok = full | {"public_base_url": BASE}
    assert Settings(**base, **ok).production_problems() == []
    no_admin = ok | {"bootstrap_admin_emails": ""}
    assert any("BOOTSTRAP_ADMIN" in p for p in Settings(**base, **no_admin).production_problems())


def test_demo_mode_keeps_personas_and_never_needs_google(seeded: Engine) -> None:
    app = create_app(seeded, Settings(demo_mode=True), clock=lambda: NOW)
    c = TestClient(app)
    assert c.get("/auth/config").json() == {"demo": True, "google": False, "password": False}
    assert c.get("/auth/google/start").status_code == 404
    assert c.post("/auth/login", json={"user_id": "u-district"}).status_code == 200


def test_the_clock_is_injected_not_read() -> None:
    assert NOW.tzinfo is UTC and isinstance(NOW, datetime)
