"""A scripted stand-in for the language model, used by agent tests (no network, no money)."""

from __future__ import annotations

import json
from collections import defaultdict, deque
from typing import Any

from aushadhi_relay.llm import LLMError, LLMRequest, LLMResponse, ToolCall, Usage

Turn = LLMResponse | Exception


def say(obj: Any) -> LLMResponse:
    """A final answer."""
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    return LLMResponse(content=text, usage=Usage(prompt_tokens=10, completion_tokens=5))


def call(name: str, **arguments: Any) -> LLMResponse:
    """A request to use a tool."""
    return LLMResponse(tool_calls=(ToolCall(id=f"c-{name}", name=name, arguments=arguments),))


class ScriptedClient:
    """Replays queued turns per agent role. An empty queue fails like a provider outage."""

    def __init__(self, **scripts: list[Turn]) -> None:
        self.queues: dict[str, deque[Turn]] = defaultdict(deque)
        for agent, turns in scripts.items():
            self.queues[agent].extend(turns)
        self.requests: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        queue = self.queues[request.agent]
        if not queue:
            raise LLMError(f"no scripted turn left for {request.agent}")
        turn = queue.popleft()
        if isinstance(turn, Exception):
            raise turn
        return turn

    def used(self, agent: str) -> int:
        return sum(1 for r in self.requests if r.agent == agent)
