from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session

from aushadhi_relay.db.llm_log import DbCallLog
from aushadhi_relay.llm import (
    BudgetedClient,
    BudgetExceeded,
    CassetteDir,
    CassetteMiss,
    LLMError,
    LLMRequest,
    LLMResponse,
    LoggedClient,
    MemoryCallLog,
    Message,
    OpenRouterClient,
    RecordingClient,
    ReplayClient,
    Role,
    ToolSpec,
    Usage,
    request_key,
)
from aushadhi_relay.llm.openrouter import build_payload

MODEL = "anthropic/claude-haiku-5.5"
NOW = datetime(2026, 12, 1, tzinfo=UTC)


def req(text: str = "hi", **kw: object) -> LLMRequest:
    return LLMRequest(
        agent="investigator",
        model=MODEL,
        messages=(Message(role=Role.USER, content=text),),
        **kw,  # type: ignore[arg-type]
    )


class Counting:
    """A stand-in provider that records how often it was called."""

    def __init__(self, cost: float = 0.001) -> None:
        self.calls = 0
        self.cost = cost

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        return LLMResponse(
            content="ok",
            usage=Usage(prompt_tokens=10, completion_tokens=5, cost_usd=self.cost),
            model=request.model,
        )


# ------------------------------------------------ OpenRouter wire format
def test_payload_asks_for_safe_routing_and_structured_output() -> None:
    schema = {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"]}
    tool = ToolSpec(
        name="get_stock", description="d", parameters={"type": "object", "properties": {}}
    )
    body = build_payload(req(tools=(tool,), response_schema=schema))
    assert body["provider"] == {"require_parameters": True, "data_collection": "deny"}
    assert "temperature" not in body and body["usage"] == {"include": True}
    assert build_payload(req(temperature=0.0))["temperature"] == 0.0
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["tools"][0]["function"]["name"] == "get_stock"
    assert "Authorization" not in json.dumps(body)  # the key never travels in the payload


def _client(handler: httpx.MockTransport) -> OpenRouterClient:
    return OpenRouterClient("sk-test", transport=handler)


def test_parses_tool_calls_usage_and_cost() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer sk-test"
        return httpx.Response(
            200,
            json={
                "id": "gen-1",
                "model": MODEL,
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "c1",
                                    "type": "function",
                                    "function": {
                                        "name": "get_stock",
                                        "arguments": '{"facility_id": "chc-01"}',
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 30, "cost": 0.000027},
            },
        )

    r = _client(httpx.MockTransport(handler)).complete(req())
    assert r.tool_calls[0].arguments == {"facility_id": "chc-01"}
    assert (r.usage.prompt_tokens, r.usage.cost_usd) == (120, 0.000027) and r.provider_id == "gen-1"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, text="boom"),
        httpx.Response(200, json={"error": {"message": "no provider supports tools"}}),
        httpx.Response(200, json={"choices": []}),
    ],
)
def test_provider_failures_become_llm_errors(response: httpx.Response) -> None:
    with pytest.raises(LLMError):
        _client(httpx.MockTransport(lambda _: response)).complete(req())


def test_a_model_that_rejects_schema_plus_tools_is_retried_without_the_schema() -> None:
    """Found by the stress run: gemini-2.5-flash-lite answers 400 to tools + response_format."""
    seen: list[bool] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append("response_format" in body)
        if "response_format" in body:
            return httpx.Response(
                400, text='{"error":{"message":"JSON response_format with tools"}}'
            )
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    tool = ToolSpec(name="t", description="d", parameters={"type": "object", "properties": {}})
    both = req(tools=(tool,), response_schema={"type": "object"})
    r = _client(httpx.MockTransport(handler)).complete(both)
    assert r.content == "{}" and seen == [True, False]
    # a 400 about anything else is not retried
    calls: list[int] = []

    def other(_: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(400, text="bad key")

    with pytest.raises(LLMError, match="400"):
        _client(httpx.MockTransport(other)).complete(both)
    assert calls == [1]


def test_network_failure_becomes_llm_error() -> None:
    def boom(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with pytest.raises(LLMError, match="network"):
        _client(httpx.MockTransport(boom)).complete(req())


# ------------------------------------------------ cassettes
def test_record_then_replay_costs_nothing_and_never_calls_the_provider(tmp_path: Path) -> None:
    live, cassettes = Counting(), CassetteDir(tmp_path)
    first = RecordingClient(live, cassettes).complete(req("question"))
    assert live.calls == 1 and not first.cached
    replay = ReplayClient(cassettes).complete(req("question"))
    assert replay.cached and replay.content == "ok"
    again = RecordingClient(live, cassettes).complete(req("question"))
    assert again.cached and live.calls == 1  # recorded once, served from disk after


def test_replay_of_an_unrecorded_request_fails_loudly(tmp_path: Path) -> None:
    with pytest.raises(CassetteMiss):
        ReplayClient(CassetteDir(tmp_path)).complete(req("never recorded"))


def test_key_depends_on_the_prompt_but_not_on_who_asked() -> None:
    assert request_key(req("a")) == request_key(req("a", case_id="case-1"))
    assert request_key(req("a")) != request_key(req("b"))
    assert request_key(req("a")) != request_key(req("a", max_tokens=5))


def test_cassettes_hold_no_secrets(tmp_path: Path) -> None:
    RecordingClient(Counting(), CassetteDir(tmp_path)).complete(req("x"))
    text = next(tmp_path.glob("*.json")).read_text()
    assert "sk-" not in text and "Authorization" not in text


# ------------------------------------------------ budget
def test_budget_refuses_before_spending() -> None:
    log, inner = MemoryCallLog(), Counting(cost=0.5)
    client = BudgetedClient(inner, log, cap_usd=0.0001)
    with pytest.raises(BudgetExceeded):
        client.complete(req("x", max_tokens=4000))
    assert inner.calls == 0  # refused up front


def test_budget_counts_what_was_actually_spent_and_stops_at_the_cap() -> None:
    log, inner = MemoryCallLog(), Counting(cost=0.004)
    client = LoggedClient(BudgetedClient(inner, log, cap_usd=0.01), log, lambda: NOW)
    client.complete(req("a", max_tokens=200))
    client.complete(req("b", max_tokens=200))
    assert log.live_spend_usd() == pytest.approx(0.008)
    with pytest.raises(BudgetExceeded):
        client.complete(req("c", max_tokens=4000))  # worst case would cross the cap
    assert inner.calls == 2
    assert [e.ok for e in log.entries] == [True, True, False]  # even the refusal is logged


def test_unpriced_models_are_refused() -> None:
    bad = LLMRequest(
        agent="x", model="mystery/model", messages=(Message(role=Role.USER, content="x"),)
    )
    with pytest.raises(BudgetExceeded, match="no price"):
        BudgetedClient(Counting(), MemoryCallLog(), 5.0).complete(bad)


def test_replays_work_even_with_no_budget_left(tmp_path: Path) -> None:
    cassettes, log = CassetteDir(tmp_path), MemoryCallLog()
    RecordingClient(Counting(), cassettes).complete(req("x"))
    stack = LoggedClient(
        RecordingClient(BudgetedClient(Counting(), log, cap_usd=0.0), cassettes), log, lambda: NOW
    )
    assert stack.complete(req("x")).cached
    assert log.entries[-1].cached and log.entries[-1].cost_usd == 0.0 and log.live_spend_usd() == 0


# ------------------------------------------------ database ledger
def test_database_ledger_sums_only_live_spend(session: Session, tmp_path: Path) -> None:
    db, cassettes = DbCallLog(session), CassetteDir(tmp_path)
    live = LoggedClient(RecordingClient(Counting(cost=0.25), cassettes), db, lambda: NOW)
    live.complete(req("a"))
    live.complete(req("b"))
    live.complete(req("a"))  # served from the cassette: logged, but free
    assert db.live_spend_usd() == pytest.approx(0.5)
    replay_only = LoggedClient(ReplayClient(cassettes), db, lambda: NOW)
    assert replay_only.complete(req("b")).cached
    assert db.live_spend_usd() == pytest.approx(0.5)


def test_database_refuses_a_replay_that_claims_a_cost(session: Session) -> None:
    from sqlalchemy.exc import IntegrityError

    from aushadhi_relay.llm.govern import CallRecord

    entry = CallRecord(
        case_id=None,
        agent="a",
        model="m",
        request_hash="h",
        request={},
        response=None,
        prompt_tokens=0,
        completion_tokens=0,
        cost_usd=0.1,
        cached=True,
        ok=True,
        error=None,
        at=NOW,
    )
    with pytest.raises(IntegrityError, match="ck_llm_replay_is_free"), session.begin_nested():
        DbCallLog(session).record(entry)
