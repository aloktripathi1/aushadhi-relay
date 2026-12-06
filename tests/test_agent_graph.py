"""The LangGraph engine is the same loop as the native one (D-042): same requests, same limits,
same failures. Equivalence is tested directly, on scripted turns, and end to end on replay."""

from __future__ import annotations

import random
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine

from aushadhi_relay.agents.graph import graph_diagram, run_agent_graph
from aushadhi_relay.agents.runtime import AgentFailure, Evidence, Tool, ToolResult, run_agent
from aushadhi_relay.config import Settings
from aushadhi_relay.evals.agent import run_agent_eval
from aushadhi_relay.llm import LLMError, ToolSpec
from scripted import ScriptedClient, Turn, call, say

CASSETTES = Path(__file__).resolve().parent.parent / "cassettes"


class Out(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str
    evidence: list[Evidence]


TOOL = Tool(
    ToolSpec(name="look", description="d", parameters={"type": "object", "properties": {}}),
    lambda args: ToolResult("saw it", ("thing:1",)),
)
GOOD = {"answer": "yes", "evidence": [{"ref": "thing:1", "claim": "c"}]}
BAD_REF = {"answer": "yes", "evidence": [{"ref": "thing:99", "claim": "c"}]}


def both(turns: list[Turn]):  # type: ignore[no-untyped-def]
    """Run the same scripted turns through both engines; return (result-or-error, requests)."""
    out = []
    for runner in (run_agent, run_agent_graph):
        client = ScriptedClient(a=list(turns))
        try:
            res: object = runner(
                client, agent="a", model="m", system="s", user="u", output_model=Out, tools=[TOOL]
            )
        except AgentFailure as exc:
            res = str(exc)
        out.append((res, client.requests))
    return out


def same_requests(a, b) -> bool:  # type: ignore[no-untyped-def]
    return [r.model_dump_json() for r in a] == [r.model_dump_json() for r in b]


def test_a_tool_then_an_answer_gives_the_same_run_and_the_same_requests() -> None:
    (n, nreq), (g, greq) = both([call("look"), say(GOOD)])
    assert n.output == g.output and (n.steps, n.tool_calls) == (g.steps, g.tool_calls) == (2, 1)
    assert n.refs_seen == g.refs_seen == frozenset({"thing:1"})
    assert same_requests(nreq, greq)  # so recorded cassettes replay under either engine


def test_one_repair_then_success_and_one_repair_then_failure_match() -> None:
    (n, nreq), (g, greq) = both([call("look"), say(BAD_REF), say(GOOD)])
    assert n.output == g.output and same_requests(nreq, greq)
    (n2, nreq2), (g2, greq2) = both([call("look"), say(BAD_REF), say(BAD_REF)])
    assert isinstance(n2, str) and n2 == g2 and "after one repair" in n2
    assert same_requests(nreq2, greq2)


@pytest.mark.parametrize(
    "turns",
    [
        [say("")],  # nothing at all
        [LLMError("down")],
        [call("nope"), say(GOOD)],  # unknown tool is refused, the model recovers
        [call("look")] * 6,  # never answers: step limit
        [say("not json"), say("{")],
    ],
)
def test_failures_and_limits_match(turns: list[Turn]) -> None:
    (n, nreq), (g, greq) = both(turns)
    if isinstance(n, str):
        assert n == g
    else:
        assert n.output == g.output
    assert same_requests(nreq, greq)


def test_random_fault_scripts_never_diverge() -> None:
    pool: list[Turn] = [
        say(GOOD), say(BAD_REF), say("x"), say(""), call("look"), call("zzz"), LLMError("e"),
    ]  # fmt: skip
    for seed in range(60):
        rng = random.Random(seed)
        turns = [rng.choice(pool) for _ in range(rng.randint(0, 8))]
        (n, nreq), (g, greq) = both(turns)
        assert isinstance(n, str) == isinstance(g, str), seed
        if isinstance(n, str):
            assert n == g, seed
        else:
            assert n.output == g.output and n.steps == g.steps, seed
        assert same_requests(nreq, greq), seed


def test_the_graph_is_inspectable() -> None:
    m = graph_diagram()
    assert "call_model" in m and "run_tools" in m and "judge" in m


def test_replay_under_langgraph_reproduces_the_native_results_with_no_cassette_misses(
    engine: Engine,
) -> None:
    def run(kind: str):  # type: ignore[no-untyped-def]
        s = Settings(
            agents_enabled=True, llm_mode="replay", cassette_dir=str(CASSETTES), agent_engine=kind
        )
        return run_agent_eval(engine, s)

    native, graph = run("native"), run("langgraph")
    assert graph.metrics["fallback_rate"] == 0 and graph.metrics["total_cost_usd"] == 0

    def key(r):  # type: ignore[no-untyped-def]
        return [(s.scenario_id, s.chosen_option, s.root_cause, s.final_state) for s in r.scenarios]

    assert key(native) == key(graph)
