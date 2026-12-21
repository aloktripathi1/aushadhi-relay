"""Production guardrails (D-044): unit tests for the pieces, API tests for the whole."""

from __future__ import annotations

import ipaddress
import json
import logging
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text

from aushadhi_relay.api import create_app
from aushadhi_relay.api.guards import (
    CSP,
    JsonFormatter,
    LoginGuard,
    SlidingWindow,
    client_ip,
    configure_logging,
    parse_networks,
)
from aushadhi_relay.config import Settings
from aushadhi_relay.db.health import check_database

GOOD_KEY = "k" * 40
PROD = {
    "environment": "production",
    "secret_key": GOOD_KEY,
    "database_url": "postgresql+psycopg://app:S3cure-pw@db:5432/relay",
    "rate_limit_enabled": True,
    "log_format": "json",
}


def prod(**over: object) -> Settings:
    return Settings(_env_file=None, **{**PROD, **over})  # type: ignore[arg-type]


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


# ------------------------------------------------ settings
def test_development_has_no_production_problems() -> None:
    assert Settings(_env_file=None).production_problems() == []  # type: ignore[call-arg]


def test_a_correct_production_demo_has_no_problems() -> None:
    assert prod().production_problems() == []


def test_the_langgraph_engine_is_refused_in_production_when_the_extra_is_not_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import aushadhi_relay.config as config

    monkeypatch.setattr(config, "find_spec", lambda name: None)
    assert any("langgraph" in p for p in prod(agent_engine="langgraph").production_problems())
    assert prod().production_problems() == []  # the default engine needs nothing extra (D-056)


@pytest.mark.parametrize(
    ("over", "needle"),
    [
        ({"secret_key": None}, "SECRET_KEY"),
        ({"secret_key": "short"}, "SECRET_KEY"),
        ({"database_url": "postgresql+psycopg://relay:relay@localhost:5432/relay"}, "DATABASE_URL"),
        ({"llm_mode": "live"}, "replay"),
        ({"llm_mode": "record"}, "replay"),
        ({"demo_mode": False}, "DEMO_PASSWORD"),
        ({"demo_mode": False, "demo_password": "tooshort"}, "DEMO_PASSWORD"),
        ({"rate_limit_enabled": False}, "RATE_LIMIT"),
        ({"log_format": "text"}, "LOG_FORMAT"),
    ],
)
def test_each_unsafe_production_setting_is_named(over: dict[str, object], needle: str) -> None:
    problems = prod(**over).production_problems()
    assert any(needle in p for p in problems), problems


def test_pilot_mode_allows_live_llm_with_a_real_password() -> None:
    s = prod(demo_mode=False, demo_password="a-long-enough-pw", llm_mode="live")
    assert s.production_problems() == []


def test_a_public_demo_may_use_the_live_model_only_on_purpose_and_with_a_key() -> None:
    """D-066: demo mode plus a spending model needs the explicit opt-in and an OpenRouter key."""
    for mode in ("live", "record"):
        assert any("ALLOW_PUBLIC_LIVE_LLM" in p for p in prod(llm_mode=mode).production_problems())
    no_key = prod(llm_mode="live", allow_public_live_llm=True).production_problems()
    assert any("OPENROUTER_API_KEY" in p for p in no_key), no_key
    ok = prod(llm_mode="live", allow_public_live_llm=True, openrouter_api_key="sk-or-x")
    assert ok.production_problems() == []
    assert ok.demo_mode is True  # still the one-click personas; nothing else is relaxed
    assert prod().allow_public_live_llm is False  # off unless set on purpose


def test_app_refuses_to_start_on_unsafe_production_settings(engine: Engine) -> None:
    with pytest.raises(RuntimeError, match=r"unsafe production settings.*SECRET_KEY"):
        create_app(engine, prod(secret_key=None))


# ------------------------------------------------ client address
NETS = parse_networks("172.16.0.0/12, 127.0.0.1/32")


def test_forwarded_for_is_ignored_unless_the_peer_is_trusted() -> None:
    assert client_ip("203.0.113.9", "198.51.100.1", NETS) == "203.0.113.9"
    assert client_ip("203.0.113.9", "198.51.100.1", []) == "203.0.113.9"


def test_forwarded_for_is_read_from_the_right() -> None:
    # a client can put anything on the left; only what our own proxy appended is believed
    assert client_ip("172.18.0.2", "6.6.6.6, 198.51.100.1", NETS) == "198.51.100.1"
    assert client_ip("172.18.0.2", "198.51.100.1, 172.18.0.5", NETS) == "198.51.100.1"


def test_garbage_forwarded_for_falls_back_to_the_peer() -> None:
    assert client_ip("172.18.0.2", "not-an-ip", NETS) == "172.18.0.2"
    assert client_ip(None, "1.2.3.4", NETS) == "unknown"
    assert client_ip("172.18.0.2", None, NETS) == "172.18.0.2"
    assert client_ip("172.18.0.2", " , ", NETS) == "172.18.0.2"
    assert ipaddress.ip_address("172.18.0.2") in NETS[0]


def test_unparseable_peer_is_not_trusted() -> None:
    assert client_ip("weird", "1.2.3.4", NETS) == "weird"


# ------------------------------------------------ limiter
def test_sliding_window_allows_then_blocks_then_recovers() -> None:
    clock = Clock()
    w = SlidingWindow(clock=clock)
    assert [w.hit("a", limit=3, window=60) for _ in range(3)] == [0, 0, 0]
    wait = w.hit("a", limit=3, window=60)
    assert 0 < wait <= 60
    assert w.hit("b", limit=3, window=60) == 0  # other keys are unaffected
    clock.t += 61
    assert w.hit("a", limit=3, window=60) == 0


def test_sliding_window_memory_is_bounded() -> None:
    w = SlidingWindow(clock=Clock(), max_keys=50)
    for i in range(500):
        w.hit(f"ip-{i}", limit=5, window=60)
    assert len(w._hits) <= 50


def test_login_guard_locks_one_address_user_pair_only() -> None:
    clock = Clock()
    g = LoginGuard(Settings(_env_file=None, login_lockout_failures=3), clock)  # type: ignore[call-arg]
    for _ in range(3):
        assert g.retry_after("1.1.1.1", "u1") == 0
        g.failed("1.1.1.1", "u1")
    assert g.retry_after("1.1.1.1", "u1") > 0
    assert g.retry_after("2.2.2.2", "u1") == 0  # a stranger cannot lock the real user out
    assert g.retry_after("1.1.1.1", "u2") == 0
    g.succeeded("1.1.1.1", "u1")
    assert g.retry_after("1.1.1.1", "u1") == 0
    for _ in range(3):
        g.failed("1.1.1.1", "u1")
    clock.t += 301
    assert g.retry_after("1.1.1.1", "u1") == 0  # lockout expires


# ------------------------------------------------ logging
def test_json_formatter_emits_one_object_with_extras_and_exceptions() -> None:
    rec = logging.LogRecord("aushadhi.access", logging.INFO, __file__, 1, "request", (), None)
    rec.status = 200  # type: ignore[attr-defined]
    doc = json.loads(JsonFormatter().format(rec))
    assert doc["msg"] == "request" and doc["status"] == 200 and doc["ts"].endswith("Z")
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        rec2 = logging.LogRecord("x", logging.ERROR, __file__, 1, "bad", (), sys.exc_info())
    assert "ValueError: boom" in json.loads(JsonFormatter().format(rec2))["exc"]


def test_configure_logging_json_and_text() -> None:
    root = logging.getLogger()
    saved, level = root.handlers[:], root.level
    try:
        configure_logging(prod())
        assert isinstance(root.handlers[0].formatter, JsonFormatter)
        configure_logging(Settings(_env_file=None))  # type: ignore[call-arg]
        assert not isinstance(root.handlers[0].formatter, JsonFormatter)
        assert logging.getLogger("uvicorn.access").disabled
    finally:
        root.handlers[:] = saved
        root.setLevel(level)
        logging.getLogger("uvicorn.access").disabled = False


# ------------------------------------------------ the whole API
def make_client(engine: Engine, **over: object) -> TestClient:
    settings = prod(
        **{
            "trusted_proxies": "127.0.0.0/8",
            "demo_mode": True,
            **over,
        }
    )
    return TestClient(create_app(engine, settings), client=("127.0.0.1", 50000))


@pytest.fixture
def client(engine: Engine) -> Iterator[TestClient]:
    yield make_client(engine)


def test_security_headers_and_request_id_on_every_response(client: TestClient) -> None:
    r = client.get("/health")
    assert r.headers["Content-Security-Policy"] == CSP
    assert "script-src 'self'" in CSP and "unsafe-inline'" not in CSP.split("style-src-attr")[0]
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["Strict-Transport-Security"].startswith("max-age=")
    assert r.headers["Cache-Control"] == "no-store"
    assert len(r.headers["X-Request-ID"]) == 32
    ui = client.get("/ui/")
    assert ui.status_code == 200 and ui.headers["Cache-Control"] == "no-cache"
    assert "Content-Security-Policy" in ui.headers


def test_a_sane_inbound_request_id_is_kept_and_a_hostile_one_replaced(client: TestClient) -> None:
    ok = client.get("/health", headers={"X-Request-ID": "abc-12345678"})
    assert ok.headers["X-Request-ID"] == "abc-12345678"
    bad = client.get("/health", headers={"X-Request-ID": "x\r\ninjected: 1 <script>"})
    assert bad.headers["X-Request-ID"] != "x\r\ninjected: 1 <script>"
    assert len(bad.headers["X-Request-ID"]) == 32


def test_api_docs_are_off_in_production_and_on_in_development(engine: Engine) -> None:
    assert make_client(engine).get("/docs").status_code == 404
    assert make_client(engine).get("/openapi.json").status_code == 404
    dev = TestClient(create_app(engine, Settings(_env_file=None, demo_mode=True)))  # type: ignore[call-arg]
    assert dev.get("/docs").status_code == 200
    assert "Strict-Transport-Security" not in dev.get("/health").headers


def test_health_endpoints(client: TestClient, engine: Engine) -> None:
    assert client.get("/healthz").json() == {"status": "alive"}
    r = client.get("/readyz")
    assert r.status_code == 200
    assert r.json() == {"status": "ready", "database": "ok", "schema": "current"}


def test_readyz_says_not_ready_without_leaking_details() -> None:
    dead = create_engine(
        "postgresql+psycopg://u:p@127.0.0.1:1/none", connect_args={"connect_timeout": 1}
    )
    r = TestClient(create_app(dead, prod())).get("/readyz")
    assert r.status_code == 503
    assert r.json() == {"status": "not_ready", "database": "unreachable"}
    assert "127.0.0.1" not in r.text and "password" not in r.text


def test_readyz_detects_an_out_of_date_schema(engine: Engine) -> None:
    with engine.begin() as conn:
        head = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        conn.execute(text("UPDATE alembic_version SET version_num = '0001'"))
    try:
        ready, details = check_database(engine)
        assert not ready and details["schema"] == "out_of_date"
    finally:
        with engine.begin() as conn:
            conn.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": head})
    assert check_database(engine)[0]


def test_readyz_without_migration_files_reports_unchecked(engine: Engine, tmp_path) -> None:  # type: ignore[no-untyped-def]
    ready, details = check_database(engine, root=tmp_path)
    assert ready and details["schema"] == "unchecked"


def test_oversized_body_is_refused_before_it_is_read(engine: Engine) -> None:
    c = make_client(engine, max_body_bytes=2048)
    r = c.post("/auth/login", content=b"x" * 5000, headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and r.json()["detail"] == "request too large"


def test_rate_limit_answers_429_with_retry_after_and_spares_health_and_static(
    engine: Engine,
) -> None:
    c = make_client(engine, rate_limit_per_minute=5)
    codes = [c.get("/health").status_code for _ in range(8)]
    assert codes[:5] == [200] * 5 and set(codes[5:]) == {429}
    limited = c.get("/health")
    assert int(limited.headers["Retry-After"]) >= 1
    assert "X-Request-ID" in limited.headers and "Content-Security-Policy" in limited.headers
    assert c.get("/healthz").status_code == 200 and c.get("/readyz").status_code == 200
    assert c.get("/ui/").status_code == 200


def test_writes_and_logins_have_their_own_tighter_limits(engine: Engine) -> None:
    c = make_client(engine, rate_limit_write_per_minute=3, rate_limit_login_per_minute=100)
    codes = [c.post("/auth/login", json={"user_id": "u-phc-01-01"}).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]
    c2 = make_client(engine, rate_limit_login_per_minute=2, rate_limit_write_per_minute=100)
    codes2 = [c2.post("/auth/login", json={"user_id": "u-phc-01-01"}).status_code for _ in range(4)]
    assert codes2 == [200, 200, 429, 429]


def test_limits_are_per_client_address_and_spoofing_does_not_help(engine: Engine) -> None:
    c = make_client(engine, rate_limit_per_minute=3)
    for _ in range(3):
        assert c.get("/health", headers={"X-Forwarded-For": "198.51.100.7"}).status_code == 200
    assert c.get("/health", headers={"X-Forwarded-For": "198.51.100.7"}).status_code == 429
    assert c.get("/health", headers={"X-Forwarded-For": "198.51.100.8"}).status_code == 200
    # a different left-hand value with the same trusted-proxy-appended right-hand one is the same
    # client, so rotating spoofed values buys nothing
    d = make_client(engine, rate_limit_per_minute=2)
    for i in range(2):
        assert (
            d.get("/health", headers={"X-Forwarded-For": f"9.9.9.{i}, 198.51.100.9"}).status_code
            == 200
        )
    assert (
        d.get("/health", headers={"X-Forwarded-For": "9.9.9.99, 198.51.100.9"}).status_code == 429
    )


def test_rate_limit_can_be_off_for_development(engine: Engine) -> None:
    c = make_client(engine, rate_limit_enabled=False, environment="development", log_format="text")
    assert {c.get("/health").status_code for _ in range(20)} == {200}


def pilot(engine: Engine, **over: object) -> TestClient:
    return make_client(engine, demo_mode=False, demo_password="correct-horse-battery", **over)


def test_repeated_bad_passwords_lock_that_user_from_that_address(engine: Engine) -> None:
    c = pilot(engine, login_lockout_failures=3, rate_limit_login_per_minute=100)
    bad = {"user_id": "u-phc-01-01", "password": "nope"}
    assert [c.post("/auth/login", json=bad).status_code for _ in range(3)] == [401, 401, 401]
    locked = c.post("/auth/login", json={**bad, "password": "correct-horse-battery"})
    assert locked.status_code == 429 and int(locked.headers["Retry-After"]) > 0
    # ... but only that user from that address
    other = c.post("/auth/login", json={"user_id": "u-chc-01", "password": "correct-horse-battery"})
    assert other.status_code == 200
    assert (
        c.post(
            "/auth/login", json={"user_id": "u-district", "password": "correct-horse-battery"}
        ).status_code
        == 200
    )


def test_a_correct_password_signs_in_and_clears_the_failures(engine: Engine) -> None:
    c = pilot(engine, login_lockout_failures=3, rate_limit_login_per_minute=100)
    for _ in range(2):
        c.post("/auth/login", json={"user_id": "u-phc-01-01", "password": "nope"})
    ok = c.post("/auth/login", json={"user_id": "u-phc-01-01", "password": "correct-horse-battery"})
    assert ok.status_code == 200 and "token" in ok.json()
    for _ in range(2):
        c.post("/auth/login", json={"user_id": "u-phc-01-01", "password": "nope"})
    assert (
        c.post(
            "/auth/login", json={"user_id": "u-phc-01-01", "password": "correct-horse-battery"}
        ).status_code
        == 200
    )


def test_a_non_ascii_password_is_a_401_not_a_crash(engine: Engine) -> None:
    c = pilot(engine)
    r = c.post("/auth/login", json={"user_id": "u-phc-01-01", "password": "पासवर्ड-é"})
    assert r.status_code == 401


def test_input_lengths_are_bounded(engine: Engine) -> None:
    c = make_client(engine)
    assert c.post("/auth/login", json={"user_id": "x" * 65}).status_code == 422
    assert c.post("/auth/login", json={"user_id": ""}).status_code == 422


def test_an_unhandled_error_is_a_clean_500_with_a_request_id(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    app = create_app(engine, prod())

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("secret detail that must not leak")

    c = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level(logging.INFO, logger="aushadhi.access"):
        r = c.get("/boom")
    assert r.status_code == 500
    body = r.json()
    assert body["detail"] == "internal error" and body["request_id"] == r.headers["X-Request-ID"]
    assert "secret detail" not in r.text
    assert any(rec.exc_info for rec in caplog.records)  # the operator still gets the traceback


def test_access_log_has_the_useful_fields_and_never_the_token(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    token = client.post("/auth/login", json={"user_id": "u-phc-01-01"}).json()["token"]
    with caplog.at_level(logging.INFO, logger="aushadhi.access"):
        client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    rec = next(r for r in caplog.records if getattr(r, "path", "") == "/auth/me")
    assert rec.status == 200 and rec.method == "GET" and rec.user == "u-phc-01-01"  # type: ignore[attr-defined]
    assert rec.ms >= 0 and rec.request_id  # type: ignore[attr-defined]
    dumped = json.dumps({k: str(v) for k, v in rec.__dict__.items()})
    assert token not in dumped


def test_a_malformed_trusted_proxy_list_stops_the_app_from_starting(engine: Engine) -> None:
    with pytest.raises(ValueError, match="does not appear to be"):
        TestClient(create_app(engine, prod(trusted_proxies="not-a-network"))).get("/health")
