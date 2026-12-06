"""Provider-neutral request and response types for language-model calls."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Wire(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class ToolCall(Wire):
    id: str
    name: str
    arguments: dict[str, Any]


class Message(Wire):
    role: Role
    content: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None  # set on role=tool messages


class ToolSpec(Wire):
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema object


class LLMRequest(Wire):
    agent: str  # which agent role is asking (investigator, planner, ...): for logs and budgets
    model: str
    messages: tuple[Message, ...]
    tools: tuple[ToolSpec, ...] = ()
    response_schema: dict[str, Any] | None = None  # JSON Schema the final answer must satisfy
    max_tokens: int = Field(default=1200, gt=0)
    # None = provider default. Some models (e.g. Claude Haiku 5.5) reject `temperature`, and with
    # require_parameters that means no route at all. Reproducibility comes from cassettes.
    temperature: float | None = None
    case_id: str | None = None  # excluded from the cassette key: it does not change the answer


class Usage(Wire):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0  # what the provider billed (0 for replays)


class LLMResponse(Wire):
    content: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    usage: Usage = Usage()
    model: str = ""
    provider_id: str = ""
    cached: bool = False  # True when replayed from a cassette: no money was spent
