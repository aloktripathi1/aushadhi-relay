"""The same bounded tool loop as `run_agent`, expressed as a LangGraph state graph (D-042).

    START -> call_model --tool calls--> run_tools --> call_model
                  |
                  +--answer--> judge --accepted--> END
                                 |
                                 +--rejected, repair left--> call_model

Everything that matters for safety is shared with the native engine, not re-implemented: the
request builder, tool execution (unknown tools refused, 4 calls per step), answer validation
(schema, evidence refs, the agent's own check) and the repair message come from `runtime`. The
graph only decides which of those runs next. It owns no case state and has no path to any case
action. Requests are byte-for-byte what the native engine sends, so recorded cassettes replay
unchanged under either engine.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from aushadhi_relay.agents.runtime import (
    AgentFailure,
    AgentRun,
    Tool,
    build_request,
    call_model,
    execute_tool_calls,
    judge_answer,
    opening_messages,
    reject_and_ask_again,
)
from aushadhi_relay.agents.schema import strict_schema
from aushadhi_relay.llm import LLMClient, LLMResponse, Message


class LoopState(TypedDict):
    messages: list[Message]
    refs: set[str]
    steps: int  # model calls made so far
    tool_calls: int
    repairs_left: int
    response: LLMResponse | None
    output: BaseModel | None
    problems: list[str]


def run_agent_graph[T: BaseModel](
    client: LLMClient,
    *,
    agent: str,
    model: str,
    system: str,
    user: str,
    output_model: type[T],
    tools: Sequence[Tool] = (),
    seed_refs: Sequence[str] = (),
    check: Callable[[T, frozenset[str]], list[str]] | None = None,
    case_id: str | None = None,
    max_steps: int = 6,
    max_tokens: int = 2000,
) -> AgentRun[T]:
    by_name = {t.spec.name: t for t in tools}
    schema = strict_schema(output_model)

    def model_node(state: LoopState) -> dict[str, Any]:
        if state["steps"] >= max_steps:
            raise AgentFailure(f"no final answer within {max_steps} steps")
        resp = call_model(
            client,
            build_request(
                agent=agent, model=model, messages=state["messages"], tools=tools,
                schema=schema, max_tokens=max_tokens, case_id=case_id,
            ),
        )  # fmt: skip
        return {"response": resp, "steps": state["steps"] + 1}

    def tools_node(state: LoopState) -> dict[str, Any]:
        resp = state["response"]
        assert resp is not None
        messages, refs = list(state["messages"]), set(state["refs"])
        ran = execute_tool_calls(resp, by_name, messages, refs)
        return {"messages": messages, "refs": refs, "tool_calls": state["tool_calls"] + ran}

    def judge_node(state: LoopState) -> dict[str, Any]:
        resp = state["response"]
        assert resp is not None
        if not resp.content:
            raise AgentFailure("the model returned neither a tool call nor an answer")
        output, problems = judge_answer(resp.content, output_model, state["refs"], check)
        if output is not None:
            return {"output": output, "problems": []}
        if state["repairs_left"] == 0:
            raise AgentFailure("unusable answer after one repair: " + "; ".join(problems)[:400])
        messages = list(state["messages"])
        reject_and_ask_again(messages, resp.content, problems)
        return {
            "messages": messages,
            "problems": problems,
            "repairs_left": state["repairs_left"] - 1,
        }

    def after_model(state: LoopState) -> str:
        resp = state["response"]
        return "run_tools" if resp is not None and resp.tool_calls else "judge"

    def after_judge(state: LoopState) -> str:
        return END if state["output"] is not None else "call_model"

    graph = StateGraph(LoopState)
    graph.add_node("call_model", model_node)
    graph.add_node("run_tools", tools_node)
    graph.add_node("judge", judge_node)
    graph.add_edge(START, "call_model")
    graph.add_conditional_edges("call_model", after_model, ["run_tools", "judge"])
    graph.add_edge("run_tools", "call_model")
    graph.add_conditional_edges("judge", after_judge, [END, "call_model"])

    initial: LoopState = {
        "messages": opening_messages(system, user),
        "refs": set(seed_refs),
        "steps": 0,
        "tool_calls": 0,
        "repairs_left": 1,
        "response": None,
        "output": None,
        "problems": [],
    }
    final = graph.compile().invoke(initial, {"recursion_limit": 4 * max_steps + 8})
    output = final["output"]
    assert output is not None and isinstance(output, output_model)
    return AgentRun(
        output, final["steps"], final["tool_calls"], frozenset(final["refs"]), final["messages"]
    )


def graph_diagram() -> str:
    """The loop as a Mermaid diagram, generated from the compiled graph (for docs and the UI)."""
    graph = StateGraph(LoopState)
    for name in ("call_model", "run_tools", "judge"):
        graph.add_node(name, lambda s: {})
    graph.add_edge(START, "call_model")
    graph.add_conditional_edges("call_model", lambda s: "judge", ["run_tools", "judge"])
    graph.add_edge("run_tools", "call_model")
    graph.add_conditional_edges("judge", lambda s: END, [END, "call_model"])
    return graph.compile().get_graph().draw_mermaid()
