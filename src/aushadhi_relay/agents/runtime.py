"""A bounded tool-use loop with schema-validated, evidence-checked output (architecture section 5).

What this loop guarantees, whatever the model says:
- at most `max_steps` model calls and 4 tool calls per step;
- tools are read-only functions we supply; unknown tools are refused;
- the final answer must parse into the agent's output model;
- every evidence reference in the answer must have been returned by a tool (or supplied in the
  prompt) in this very run, so evidence cannot be invented;
- one repair round is offered for a fixable answer; after that the run fails and the caller
  falls back to the deterministic rules.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aushadhi_relay.agents.schema import strict_schema
from aushadhi_relay.llm import (
    LLMClient,
    LLMError,
    LLMRequest,
    LLMResponse,
    Message,
    Role,
    ToolSpec,
)
from aushadhi_relay.observability import note_guardrail, span


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: str = Field(description="A reference exactly as returned by a tool, e.g. note:note-s09-1")
    claim: str = Field(description="What this evidence shows, in one sentence")


@dataclass(frozen=True)
class ToolResult:
    text: str
    refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Tool:
    spec: ToolSpec
    fn: Callable[[Mapping[str, Any]], ToolResult]


class AgentFailure(Exception):
    """The agent could not produce a usable answer. The caller must fall back to rules."""


@dataclass
class AgentRun[T: BaseModel]:
    output: T
    steps: int
    tool_calls: int
    refs_seen: frozenset[str]
    transcript: list[Message] = field(default_factory=list)


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
MAX_TOOL_CALLS_PER_STEP = 4


def parse_json(text: str) -> Any:
    return json.loads(_FENCE.sub("", text.strip()))


def build_request(
    *,
    agent: str,
    model: str,
    messages: Sequence[Message],
    tools: Sequence[Tool],
    schema: dict[str, Any],
    max_tokens: int,
    case_id: str | None,
) -> LLMRequest:
    return LLMRequest(
        agent=agent,
        model=model,
        messages=tuple(messages),
        tools=tuple(t.spec for t in tools),
        response_schema=schema,
        max_tokens=max_tokens,
        case_id=case_id,
    )


def call_model(client: LLMClient, request: LLMRequest) -> LLMResponse:
    try:
        return client.complete(request)
    except LLMError as exc:
        raise AgentFailure(f"{type(exc).__name__}: {exc}") from exc


def execute_tool_calls(
    resp: LLMResponse, by_name: Mapping[str, Tool], messages: list[Message], refs: set[str]
) -> int:
    """Append the assistant turn and one tool message per call. Returns how many calls ran."""
    messages.append(Message(role=Role.ASSISTANT, content=resp.content, tool_calls=resp.tool_calls))
    calls = resp.tool_calls[:MAX_TOOL_CALLS_PER_STEP]
    for call in calls:
        tool = by_name.get(call.name)
        with span("tool", call.name, input=dict(call.arguments)) as sp:
            if tool is None:
                text = f"error: no such tool '{call.name}'"
                note_guardrail("unknown_tool")
            else:
                try:
                    result = tool.fn(call.arguments)
                    refs.update(result.refs)
                    text = result.text
                except (KeyError, ValueError, TypeError) as exc:
                    text = f"error: {exc}"
                    note_guardrail("tool_arguments_rejected")
            failed = text.startswith("error:")
            sp.update(
                output=text,
                metadata={"failed": failed, "known_tool": tool is not None},
                level="WARNING" if failed else None,
                status_message=text if failed else None,
            )
        messages.append(Message(role=Role.TOOL, content=text, tool_call_id=call.id))
    return len(calls)


def judge_answer[T: BaseModel](
    content: str,
    output_model: type[T],
    refs: set[str],
    check: Callable[[T, frozenset[str]], list[str]] | None,
) -> tuple[T | None, list[str]]:
    """Validate a final answer: schema, evidence refs, then the agent's own check."""
    problems: list[str] = []
    output: T | None = None
    try:
        output = output_model.model_validate(parse_json(content))
    except (ValueError, ValidationError) as exc:
        problems.append(f"the reply is not valid JSON for the schema: {str(exc)[:300]}")
    if output is not None:
        problems += _unknown_refs(output, refs)
        if check is not None:
            problems += check(output, frozenset(refs))
    return (output if not problems else None), problems


def reject_and_ask_again(messages: list[Message], content: str, problems: list[str]) -> None:
    note_guardrail("agent_answer_rejected")
    messages.append(Message(role=Role.ASSISTANT, content=content))
    messages.append(
        Message(
            role=Role.USER,
            content="Your answer was rejected: "
            + "; ".join(problems)
            + ". Reply with corrected JSON only.",
        )
    )


def opening_messages(system: str, user: str) -> list[Message]:
    return [Message(role=Role.SYSTEM, content=system), Message(role=Role.USER, content=user)]


def run_agent[T: BaseModel](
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
    messages = opening_messages(system, user)
    refs: set[str] = set(seed_refs)
    n_tool_calls, repairs_left = 0, 1

    for step in range(1, max_steps + 1):
        resp = call_model(
            client,
            build_request(
                agent=agent, model=model, messages=messages, tools=tools, schema=schema,
                max_tokens=max_tokens, case_id=case_id,
            ),
        )  # fmt: skip
        if resp.tool_calls:
            n_tool_calls += execute_tool_calls(resp, by_name, messages, refs)
            continue
        if not resp.content:
            raise AgentFailure("the model returned neither a tool call nor an answer")
        output, problems = judge_answer(resp.content, output_model, refs, check)
        if output is not None:
            return AgentRun(output, step, n_tool_calls, frozenset(refs), messages)
        if repairs_left == 0:
            raise AgentFailure("unusable answer after one repair: " + "; ".join(problems)[:400])
        repairs_left -= 1
        reject_and_ask_again(messages, resp.content, problems)
    raise AgentFailure(f"no final answer within {max_steps} steps")


def tool_trace(
    transcript: Sequence[Message], preview: int = 500, limit: int = 12
) -> list[dict[str, Any]]:
    """What the agent looked at: each tool call with its arguments and a short result preview."""
    answers = {m.tool_call_id: (m.content or "") for m in transcript if m.role is Role.TOOL}
    steps: list[dict[str, Any]] = []
    for m in transcript:
        for call in m.tool_calls:
            result = answers.get(call.id, "")
            steps.append(
                {
                    "tool": call.name,
                    "args": call.arguments,
                    "result": result[:preview],
                    "failed": result.startswith("error:"),
                }
            )
    return steps[:limit]


def _unknown_refs(output: BaseModel, seen: set[str]) -> list[str]:
    cited = [e.ref for e in getattr(output, "evidence", [])]
    bad = sorted({r for r in cited if r not in seen})
    return [f"evidence ref '{r}' was not returned by any tool" for r in bad]
