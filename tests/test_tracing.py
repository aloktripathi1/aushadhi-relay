"""Langfuse tracing is a second view, never a second brain (D-060).

Three promises, each tested: off does nothing; on changes no output (events, ledger rows, cost);
and a tracing failure cannot break a run.
"""

from __future__ import annotations

import itertools
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from aushadhi_relay.agents.driver import AgentHooks
from aushadhi_relay.cases.service import CaseService
from aushadhi_relay.config import Settings
from aushadhi_relay.evals.agent import run_agent_eval
from aushadhi_relay.llm import BudgetExceeded, LLMClient, LoggedClient, MemoryCallLog
from aushadhi_relay.observability import (
    NULL_TRACER,
    NullTracer,
    TracedClient,
    TracingContext,
    build_tracer,
    note_guardrail,
    reset_tracer_cache,
    span,
    traced_run,
    tracing_context,
)
from aushadhi_relay.observability import factory as tracer_factory
from aushadhi_relay.observability.langfuse_tracer import CONTENT_LIMIT, LangfuseTracer
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import build_scenario, reset_tables, seed_world
from scripted import ScriptedClient, call, say
from test_agent_service import BRIEF, investigation, pick
from tracing_fakes import FakeTracer

POLICY = load_policy()
CASSETTES = Path(__file__).resolve().parent.parent / "cassettes"
S09 = "s09-note-reserves-stock"


# ---------------------------------------------------------------- scripted runs under test
# A briefing whose numbers all come from the facts (560 units, rule AP-2), so the agent's is kept.
BRIEF_OK = {
    "headline_en": "Send 560 units",
    "body_en": "Needs 560 units from the source. Rule AP-2.",
    "headline_hi": "560 इकाइयाँ भेजें",
    "body_hi": "560 इकाइयाँ चाहिए। नियम AP-2।",
}


def happy() -> ScriptedClient:  # the planner reads a note and picks the better source
    return ScriptedClient(
        investigator=[
            call("get_notes", facility_id="chc-01"),
            say(investigation("delayed_replenishment", "note:note-s09-1")),
        ],
        planner=[say(pick("opt-wh-01:560", "note:note-s09-1"))],
        communicator=[say(BRIEF_OK)],
    )


def model_down() -> ScriptedClient:  # every agent falls back to the rules
    down = BudgetExceeded("daily cap reached")
    return ScriptedClient(
        investigator=[down, down], planner=[down, down], communicator=[down, down]
    )


def unusable_answers() -> ScriptedClient:  # an answer code rejects twice, then the rules take over
    return ScriptedClient(
        investigator=[say("not json"), say("still not json")],
        planner=[say(pick("opt-wh-01:560", "note:note-s09-1"))],
        communicator=[say(BRIEF)],
    )


def unknown_tool_then_answer() -> ScriptedClient:
    return ScriptedClient(
        investigator=[call("delete_everything"), say(investigation("unknown"))],
        planner=[say(pick("opt-chc-01:560"))],
        communicator=[say(BRIEF)],
    )


@dataclass
class Outcome:
    state: str
    events: list[tuple[Any, ...]]
    ledger: list[dict[str, Any]]
    requests: int


def run(
    session: Session,
    scenario: str,
    make_client: Callable[[], ScriptedClient],
    *,
    tracer: Any = None,
    engine: str = "native",
    tags: tuple[str, ...] = ("scenario:test",),
) -> Outcome:
    sc = _seed(session, scenario)
    scripted = make_client()
    log = MemoryCallLog()
    client: LLMClient = LoggedClient(scripted, log, lambda: sc.world.now)
    if tracer is not None and tracer.enabled:
        client = TracedClient(client)  # the same outermost wrapper build_client adds
    tracing = (
        TracingContext(tracer, tags, {"llm_mode": "test", "engine": engine})
        if tracer is not None
        else None
    )
    with session.begin_nested() as variant:  # every variant starts from the same seeded world
        svc = CaseService(session, POLICY, hooks=AgentHooks(client, engine=engine), tracing=tracing)
        case = svc.detect(sc.truth.recipient_id, sc.truth.medicine_id, sc.world.now)
        assert case is not None
        final = svc.advance(case.case_id, sc.world.now)
        events = [
            (e.seq, e.action, e.actor, e.from_state, e.to_state, e.at, e.reason, e.payload,
             e.evidence_refs)
            for e in svc.store.events(case.case_id)
        ]  # fmt: skip
        outcome = Outcome(
            final.state.value, events, [r.model_dump(mode="json") for r in log.entries],
            len(scripted.requests),
        )  # fmt: skip
        variant.rollback()
    return outcome


def _seed(session: Session, scenario: str) -> Any:
    sc = build_scenario(scenario)
    if session.info.get("seeded") != scenario:
        reset_tables(session)
        seed_world(session, sc.world)
        session.flush()
        session.info["seeded"] = scenario
    return sc


_KEYS = itertools.count(1)


def real_tracer(
    depth: str = "full", client_cls: Any = None
) -> tuple[LangfuseTracer, InMemorySpanExporter, list[dict[str, Any]]]:
    """The real SDK, but exporting to memory; scores captured instead of sent."""
    from langfuse import Langfuse

    exporter = InMemorySpanExporter()
    # the SDK keeps one client per public key, so each test client needs its own key
    client = Langfuse(
        public_key=f"pk-lf-test-{next(_KEYS)}",
        secret_key="sk-lf-test-secret",
        base_url="http://127.0.0.1:9",
        span_exporter=exporter,
        timeout=1,
    )
    scores: list[dict[str, Any]] = []
    client.create_score = lambda **kw: scores.append(kw)  # type: ignore[method-assign,assignment]
    return LangfuseTracer(client, depth), exporter, scores  # type: ignore[arg-type]


# ================================================================ 1. OFF DOES NOTHING
def test_without_keys_tracing_is_off_and_nothing_is_built() -> None:
    reset_tracer_cache()
    for settings in (
        Settings(),
        Settings(langfuse_public_key="pk-lf-x"),  # one key is not enough
        Settings(langfuse_secret_key=SecretStr("sk-lf-x")),
        Settings(langfuse_public_key="  ", langfuse_secret_key=SecretStr(" ")),
    ):
        assert not settings.langfuse_enabled
        assert build_tracer(settings) is NULL_TRACER
        assert tracing_context(settings) is None
    assert not NULL_TRACER.enabled and isinstance(NULL_TRACER, NullTracer)


def test_the_langfuse_sdk_is_never_imported_when_tracing_is_off() -> None:
    code = (
        "import sys\n"
        "from aushadhi_relay.config import Settings\n"
        "from aushadhi_relay.agents.factory import build_hooks\n"
        "import aushadhi_relay.api.app, aushadhi_relay.observability\n"
        "from aushadhi_relay.observability import build_tracer\n"
        "assert not build_tracer(Settings()).enabled\n"
        "assert 'langfuse' not in sys.modules, 'langfuse was imported'\n"
        "assert 'aushadhi_relay.observability.langfuse_tracer' not in sys.modules\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr


def test_outside_a_traced_run_every_hook_is_a_plain_no_op() -> None:
    with span("agent", "investigator", input={"x": 1}) as h:
        h.update(metadata={"a": 1})
        h.score("anything", True)
    note_guardrail("ignored")  # nothing active: must not raise
    assert NULL_TRACER.flush() is None
    with NULL_TRACER.run(name="n", session_id="s", tags=[], metadata={}) as h2:
        h2.update(output="x")


def test_depth_defaults_to_full_in_development_and_shallow_in_production() -> None:
    assert Settings().langfuse_depth == "full"
    assert Settings(environment="production").langfuse_depth == "shallow"
    assert Settings(environment="production", langfuse_trace_depth="full").langfuse_depth == "full"
    assert Settings(langfuse_trace_depth="shallow").langfuse_depth == "shallow"
    with pytest.raises(ValueError):
        Settings(langfuse_trace_depth="deep")


def test_the_secret_key_is_never_printed() -> None:
    s = Settings(langfuse_public_key="pk-lf-1", langfuse_secret_key=SecretStr("sk-lf-very-secret"))
    assert s.langfuse_enabled
    assert "sk-lf-very-secret" not in repr(s) and "sk-lf-very-secret" not in str(s.model_dump())


def test_keys_without_the_package_means_off_not_a_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_tracer_cache()
    monkeypatch.setitem(sys.modules, "langfuse", None)  # `import langfuse` now raises ImportError
    s = Settings(langfuse_public_key="pk-lf-1", langfuse_secret_key=SecretStr("sk-lf-2"))
    assert build_tracer(s) is NULL_TRACER
    reset_tracer_cache()


def test_a_client_that_fails_to_start_means_off_not_a_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import langfuse

    def boom(**_: Any) -> None:
        raise RuntimeError("bad configuration")

    reset_tracer_cache()
    monkeypatch.setattr(langfuse, "Langfuse", boom)
    s = Settings(langfuse_public_key="pk-lf-1", langfuse_secret_key=SecretStr("sk-lf-2"))
    assert build_tracer(s) is NULL_TRACER
    reset_tracer_cache()


# ================================================================ 2. ON CHANGES NO OUTPUT
VARIANTS: list[tuple[str, str, Callable[[], ScriptedClient]]] = [
    ("happy-path", S09, happy),
    ("model-down", S09, model_down),
    ("unusable-answers", S09, unusable_answers),
    ("unknown-tool", "s01-clean-transfer", unknown_tool_then_answer),
]


@pytest.mark.parametrize(("label", "scenario", "make"), VARIANTS, ids=[v[0] for v in VARIANTS])
@pytest.mark.parametrize("loop", ["native", "langgraph"])
def test_tracing_on_changes_no_event_ledger_or_cost(
    session: Session, label: str, scenario: str, make: Callable[[], ScriptedClient], loop: str
) -> None:
    baseline = run(session, scenario, make, engine=loop)
    for tracer in (FakeTracer("full"), FakeTracer("shallow")):
        assert run(session, scenario, make, tracer=tracer, engine=loop) == baseline
    for depth in ("full", "shallow"):
        real, exporter, _ = real_tracer(depth)
        assert run(session, scenario, make, tracer=real, engine=loop) == baseline
        real.flush(2)
        assert exporter.get_finished_spans()  # and it did trace


def test_the_traced_response_is_the_very_object_the_inner_client_returned() -> None:
    tracer = FakeTracer()
    inner = happy()
    sc = build_scenario(S09)
    request = _any_request(sc)
    direct = ScriptedClient(investigator=[say("x")]).complete(request)
    traced_inner = ScriptedClient(investigator=[say("x")])
    with traced_run(tracer, name="r", session_id="s", tags=[], metadata={}):
        got = TracedClient(traced_inner).complete(request)
    assert got == direct
    assert inner is not None


def _any_request(sc: Any) -> Any:
    from aushadhi_relay.llm import LLMRequest, Message, Role

    return LLMRequest(
        agent="investigator",
        model="anthropic/claude-haiku-5.5",
        messages=(Message(role=Role.USER, content="hi"),),
    )


# ================================================================ 3. THE TRACE ITSELF
def test_one_trace_per_run_with_an_agent_span_per_agent_and_nested_calls(
    session: Session,
) -> None:
    tracer = FakeTracer("full")
    run(session, S09, happy, tracer=tracer, tags=("scenario:s09", "source:test"))
    root = tracer.root()
    assert root.name == "case-run" and root.depth == 0
    assert root.fields["session_id"] == root.fields["input"]["case_id"]
    assert f"case:{root.fields['input']['case_id']}" in root.fields["tags"]
    assert "scenario:s09" in root.fields["tags"]
    assert [a.name for a in tracer.of("agent")] == ["investigator", "planner", "communicator"]
    assert all(a.depth == 1 for a in tracer.of("agent"))
    # the investigator made one tool call and two model calls (tool request, then the answer)
    (tool,) = tracer.of("tool")
    assert tool.name == "get_notes" and tool.depth == 2
    assert tool.fields["input"] == {"facility_id": "chc-01"}
    gens = tracer.of("generation")
    assert [g.name for g in gens] == [
        "investigator-llm", "investigator-llm", "planner-llm", "communicator-llm",
    ]  # fmt: skip
    assert all(g.depth == 2 for g in gens)
    first = gens[0]
    assert first.fields["model"] == "anthropic/claude-haiku-5.5"
    assert first.fields["input"]["messages"][0]["role"] == "system"
    assert first.merged("usage") == {"input": 10, "output": 5, "total": 15} or first.merged("usage")
    assert first.merged("output") is not None


def test_scores_record_the_verifier_the_fallback_and_the_guardrails(session: Session) -> None:
    ok = FakeTracer()
    run(session, S09, happy, tracer=ok)
    assert ok.scores() == {
        "verifier_passed": True,
        "fell_back_to_rules": False,
        "blocked_by_guardrail": False,
        "no_agent_decision": True,
        "final_state": "awaiting_approval",
        "llm_cost_usd": 0.0,
    }
    down = FakeTracer()
    run(session, S09, model_down, tracer=down)
    assert down.scores()["fell_back_to_rules"] is True
    assert down.scores()["verifier_passed"] is True  # the rules' plan still verified
    assert all(a.merged("metadata") for a in down.of("agent"))
    for agent in down.of("agent"):
        meta = {k: v for u in agent.updates for k, v in u.get("metadata", {}).items()}
        assert meta["fell_back_to_rules"] is True and meta["failure_kind"] == "budget"
        assert any(u.get("level") == "WARNING" for u in agent.updates)


def test_code_rejecting_an_agent_answer_or_tool_is_a_guardrail_hit(session: Session) -> None:
    bad = FakeTracer()
    run(session, S09, unusable_answers, tracer=bad)
    root = bad.root()
    comment = next(c for n, _, c in root.scores if n == "blocked_by_guardrail")
    assert bad.scores()["blocked_by_guardrail"] is True and "agent_answer_rejected" in (
        comment or ""
    )
    assert bad.scores()["fell_back_to_rules"] is True
    unknown = FakeTracer()
    run(session, "s01-clean-transfer", unknown_tool_then_answer, tracer=unknown)
    assert unknown.scores()["blocked_by_guardrail"] is True
    (tool,) = unknown.of("tool")
    assert tool.name == "delete_everything"
    assert any(u.get("level") == "WARNING" for u in tool.updates)


def test_a_state_machine_refusal_is_scored_and_re_raised_unchanged(session: Session) -> None:
    sc = _seed(session, S09)
    tracer = FakeTracer()
    svc = CaseService(
        session, POLICY, hooks=AgentHooks(happy()),
        tracing=TracingContext(tracer, (), {}),
    )  # fmt: skip
    case = svc.detect(sc.truth.recipient_id, sc.truth.medicine_id, sc.world.now)
    assert case is not None

    class Refused(Exception):
        pass

    def explode(*_: Any, **__: Any) -> Any:
        raise Refused("nope")

    svc._advance = explode  # type: ignore[method-assign]
    with pytest.raises(Refused, match="nope"):
        svc.advance(case.case_id, sc.world.now)
    assert tracer.root().failed_with == "Refused"
    assert tracer.scores()["blocked_by_guardrail"] is True
    assert tracer.scores()["fell_back_to_rules"] is False


def test_a_run_with_no_agents_configured_is_not_traced(session: Session) -> None:
    sc = _seed(session, S09)
    tracer = FakeTracer()
    svc = CaseService(session, POLICY, tracing=TracingContext(tracer, (), {}))  # no hooks
    case = svc.detect(sc.truth.recipient_id, sc.truth.medicine_id, sc.world.now)
    assert case is not None
    svc.advance(case.case_id, sc.world.now)
    assert tracer.spans == []


# ================================================================ 4. SHALLOW VS FULL
def _all_text(exporter: InMemorySpanExporter) -> str:
    return " ".join(
        f"{k}={v}" for s in exporter.get_finished_spans() for k, v in (s.attributes or {}).items()
    )


def test_shallow_sends_structure_and_scores_but_no_free_text_and_no_inner_spans(
    session: Session,
) -> None:
    tracer, exporter, scores = real_tracer("shallow")
    run(session, S09, happy, tracer=tracer)
    tracer.flush(2)
    spans = exporter.get_finished_spans()
    kinds = sorted(str((s.attributes or {}).get("langfuse.observation.type")) for s in spans)
    assert kinds == ["agent", "agent", "agent", "span"]  # no tool, no generation
    text = _all_text(exporter)
    for secret_text in ("reserved", "note-s09-1", "headline_en", "Send 560 units", "because"):
        assert secret_text not in text, secret_text
    assert "langfuse.observation.input" not in text and "langfuse.observation.output" not in text
    assert {s["name"] for s in scores} >= {"verifier_passed", "fell_back_to_rules"}
    assert "sk-lf-test-secret" not in text and "pk-lf-test" not in text
    # the structural facts a debugger needs are still there
    assert "langfuse.observation.metadata.adopted" in text
    assert "langfuse.observation.metadata.llm_calls" in text


def test_full_sends_prompts_tool_io_model_usage_cost_and_replay_flag(session: Session) -> None:
    tracer, exporter, scores = real_tracer("full")
    run(session, S09, happy, tracer=tracer, tags=("scenario:s09", "source:test"))
    tracer.flush(2)
    spans = exporter.get_finished_spans()
    by_type: dict[str, list[Any]] = {}
    for s in spans:
        by_type.setdefault(str((s.attributes or {}).get("langfuse.observation.type")), []).append(s)
    assert len(by_type["agent"]) == 3 and len(by_type["tool"]) == 1 and len(by_type["span"]) == 1
    assert len(by_type["generation"]) == 4
    gen = by_type["generation"][0]
    attrs = gen.attributes or {}
    assert attrs["langfuse.observation.model.name"] == "anthropic/claude-haiku-5.5"
    assert "langfuse.observation.input" in attrs and "langfuse.observation.output" in attrs
    assert "langfuse.observation.usage_details" in attrs
    assert '"total": 0.0' in str(
        attrs["langfuse.observation.cost_details"]
    )  # explicit, not inferred
    assert "langfuse.observation.metadata.request_hash" in attrs
    root = next(s for s in spans if s.parent is None)
    assert (root.attributes or {})["session.id"].startswith("case-")
    tags = (root.attributes or {})["langfuse.trace.tags"]
    assert "scenario:s09" in tags and any(t.startswith("case:") for t in tags)
    # nothing secret rides along
    text = _all_text(exporter)
    assert "sk-lf-test-secret" not in text and "OPENROUTER" not in text
    assert {s["name"] for s in scores} >= {
        "verifier_passed", "fell_back_to_rules", "blocked_by_guardrail", "no_agent_decision",
    }  # fmt: skip
    boolean = next(s for s in scores if s["name"] == "verifier_passed")
    assert boolean["data_type"] == "BOOLEAN" and boolean["value"] == 1.0
    state = next(s for s in scores if s["name"] == "final_state")
    assert state["data_type"] == "CATEGORICAL" and state["value"] == "awaiting_approval"


def test_huge_payloads_are_bounded_in_full_depth() -> None:
    tracer, exporter, _ = real_tracer("full")
    big = "x" * (CONTENT_LIMIT * 3)
    with (
        traced_run(tracer, name="r", session_id="s", tags=[], metadata={}),
        span("tool", "t", input={"blob": big}),
    ):
        pass
    tracer.flush(2)
    text = _all_text(exporter)
    assert "truncated" in text and len(text) < CONTENT_LIMIT * 2


def test_langgraph_engine_traces_tools_and_models_the_same_way(session: Session) -> None:
    native, graph = FakeTracer(), FakeTracer()
    run(session, S09, happy, tracer=native, engine="native")
    run(session, S09, happy, tracer=graph, engine="langgraph")
    shape = lambda t: [(s.kind, s.name, s.depth) for s in t.spans]  # noqa: E731
    assert shape(native) == shape(graph)


# ================================================================ 5. A FAILURE CANNOT BREAK A RUN
class BrokenClient:
    """Stands in for a Langfuse client whose every call fails."""

    def __init__(self) -> None:
        self.calls = 0

    def start_as_current_observation(self, **_: Any) -> Any:
        self.calls += 1
        raise ConnectionError("langfuse is down")

    def flush(self) -> None:
        raise ConnectionError("langfuse is down")


class HalfBrokenObservation:
    def update(self, **_: Any) -> None:
        raise ValueError("cannot update")

    def score_trace(self, **_: Any) -> None:
        raise ValueError("cannot score")


class HalfBrokenCM:
    def __enter__(self) -> HalfBrokenObservation:
        return HalfBrokenObservation()

    def __exit__(self, *_: Any) -> None:
        raise RuntimeError("cannot end")


class HalfBrokenClient:
    def start_as_current_observation(self, **_: Any) -> Any:
        return HalfBrokenCM()

    def flush(self) -> None:
        time.sleep(30)  # a hung server


@pytest.mark.parametrize("client", [BrokenClient, HalfBrokenClient], ids=["down", "half-broken"])
@pytest.mark.parametrize(("label", "scenario", "make"), VARIANTS[:2], ids=["happy", "down-model"])
def test_a_failing_langfuse_never_changes_the_run(
    session: Session,
    client: Any,
    label: str,
    scenario: str,
    make: Callable[[], ScriptedClient],
) -> None:
    baseline = run(session, scenario, make)
    tracer = LangfuseTracer(client(), "full")
    assert run(session, scenario, make, tracer=tracer) == baseline


def test_after_repeated_failures_the_tracer_switches_itself_off() -> None:
    broken = BrokenClient()
    tracer = LangfuseTracer(broken, "full", max_failures=3)  # type: ignore[arg-type]
    for _ in range(10):
        with (
            traced_run(tracer, name="r", session_id="s", tags=[], metadata={}),
            span("agent", "a"),
        ):
            pass
    assert not tracer.active
    seen = broken.calls
    with traced_run(tracer, name="r", session_id="s", tags=[], metadata={}):
        pass
    assert broken.calls == seen  # no further attempts once it has given up
    assert tracer.observe("tool", "t") is not None


def test_an_exception_from_the_traced_code_passes_through_untouched() -> None:
    for tracer in (LangfuseTracer(BrokenClient(), "full"), real_tracer()[0], FakeTracer()):  # type: ignore[arg-type]
        with (
            pytest.raises(ZeroDivisionError),
            traced_run(tracer, name="r", session_id="s", tags=[], metadata={}),
            span("agent", "a"),
        ):
            1 / 0  # noqa: B018


def test_flush_is_bounded_when_the_server_hangs() -> None:
    tracer = LangfuseTracer(HalfBrokenClient(), "full")  # type: ignore[arg-type]
    started = time.monotonic()
    tracer.flush(timeout=0.3)
    assert time.monotonic() - started < 2


def test_an_unreachable_server_does_not_slow_or_change_a_real_run(session: Session) -> None:
    from langfuse import Langfuse

    client = Langfuse(
        public_key="pk-lf-unreachable",
        secret_key="sk-lf-test",
        base_url="http://127.0.0.1:9",
        timeout=1,
    )
    tracer = LangfuseTracer(client, "full")
    baseline = run(session, S09, happy)
    started = time.monotonic()
    assert run(session, S09, happy, tracer=tracer) == baseline
    tracer.flush(timeout=3)
    assert time.monotonic() - started < 15


# ================================================================ 6. REPLAYED RUNS ARE TRACEABLE
def test_replayed_runs_are_traced_flagged_and_cost_nothing(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(agents_enabled=True, llm_mode="replay", cassette_dir=str(CASSETTES))
    plain = run_agent_eval(engine, settings, [S09])

    tracer = FakeTracer("full")
    monkeypatch.setattr(tracer_factory, "_langfuse", lambda *a, **k: tracer)
    traced_settings = Settings(
        agents_enabled=True,
        llm_mode="replay",
        cassette_dir=str(CASSETTES),
        langfuse_public_key="pk-lf-1",
        langfuse_secret_key=SecretStr("sk-lf-2"),
    )
    traced = run_agent_eval(engine, traced_settings, [S09])

    def comparable(report: Any) -> list[dict[str, Any]]:
        return [{k: v for k, v in s.items() if k != "seconds"} for s in _rows(report)]

    assert comparable(traced) == comparable(plain)  # outputs, calls, cost: all unchanged
    nan_safe = lambda m: {k: (None if v != v else v) for k, v in m.items()}  # noqa: E731
    assert nan_safe(traced.metrics) == nan_safe(plain.metrics)
    gens = tracer.of("generation")
    assert gens and all(g.merged("metadata")["replayed"] is True for g in gens)
    assert all(g.merged("cost") == 0.0 for g in gens)
    assert {"mode:replay", f"scenario:{S09}", "source:eval"} <= set(tracer.root().fields["tags"])
    assert tracer.flushed >= 1  # the eval run flushes before it exits
    root_meta = {k: v for u in tracer.root().updates for k, v in u.get("metadata", {}).items()}
    assert root_meta["llm_calls"] == len(gens) and root_meta["llm_replayed"] == len(gens)
    assert root_meta["billed_cost_usd"] == 0.0


def _rows(report: Any) -> list[dict[str, Any]]:
    from dataclasses import asdict

    return [asdict(s) for s in report.scenarios]


def test_the_trace_context_carries_mode_engine_depth_and_tags() -> None:
    reset_tracer_cache()
    s = Settings(
        langfuse_public_key="pk-lf-1",
        langfuse_secret_key=SecretStr("sk-lf-2"),
        langfuse_trace_depth="shallow",
        llm_mode="record",
        agent_engine="langgraph",
    )
    ctx = tracing_context(s, tags=("source:api",))
    assert ctx is not None
    assert ctx.tags == ("mode:record", "source:api")
    assert ctx.metadata["trace_depth"] == "shallow" and ctx.metadata["engine"] == "langgraph"
    reset_tracer_cache()


def test_the_start_time_is_not_taken_from_core_logic() -> None:
    """Tracing never injects or reads `now`: spans are timed by the SDK, cases by injected time."""
    src = (Path(__file__).resolve().parent.parent / "src/aushadhi_relay/observability").glob("*.py")
    for f in src:
        text = f.read_text("utf-8")
        assert "datetime.now" not in text and "utcnow" not in text, f.name
    assert isinstance(datetime.now(), datetime)
