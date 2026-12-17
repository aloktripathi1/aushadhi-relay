"""A model client wrapper that traces each call as a generation (D-060). Outermost in the stack.

It sees every call the ledger sees, including budget refusals and replay misses, and it returns
the inner client's response object unchanged. Outside a traced run it is a plain pass-through.
"""

from __future__ import annotations

from typing import Any

from aushadhi_relay.llm import LLMClient, LLMError, LLMRequest, LLMResponse
from aushadhi_relay.llm.cassette import request_key
from aushadhi_relay.observability.tracing import current_run, span


def _prompt(request: LLMRequest) -> dict[str, Any]:
    return {
        "messages": [m.model_dump(mode="json", exclude_none=True) for m in request.messages],
        "tools": [t.name for t in request.tools],
        "response_schema": request.response_schema is not None,
    }


class TracedClient:
    def __init__(self, inner: LLMClient) -> None:
        self._inner = inner

    def complete(self, request: LLMRequest) -> LLMResponse:
        active = current_run()
        if active is None:
            return self._inner.complete(request)
        key = request_key(request)
        with span(
            "generation",
            f"{request.agent}-llm",
            model=request.model,
            model_parameters={"max_tokens": request.max_tokens},
            input=_prompt(request),
            metadata={"agent": request.agent, "request_hash": key},
        ) as gen:
            active.totals.calls += 1
            try:
                resp = self._inner.complete(request)
            except LLMError as exc:
                active.totals.failed += 1
                gen.update(
                    level="ERROR",
                    status_message=f"{type(exc).__name__}: {exc}",
                    metadata={"error": type(exc).__name__},
                )
                raise
            usage = resp.usage
            billed = 0.0 if resp.cached else usage.cost_usd  # same rule as the ledger
            active.totals.prompt_tokens += usage.prompt_tokens
            active.totals.completion_tokens += usage.completion_tokens
            active.totals.billed_cost_usd += billed
            if resp.cached:
                active.totals.replayed += 1
            gen.update(
                model=resp.model or request.model,
                output={
                    "content": resp.content,
                    "tool_calls": [c.model_dump(mode="json") for c in resp.tool_calls],
                },
                usage={
                    "input": usage.prompt_tokens,
                    "output": usage.completion_tokens,
                    "total": usage.prompt_tokens + usage.completion_tokens,
                },
                cost=billed,
                metadata={
                    "replayed": resp.cached,
                    "recorded_cost_usd": usage.cost_usd if resp.cached else None,
                    "provider_id": resp.provider_id,
                    "request_hash": key,
                    "agent": request.agent,
                },
            )
            return resp
