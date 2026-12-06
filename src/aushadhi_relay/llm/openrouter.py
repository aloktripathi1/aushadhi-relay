"""OpenRouter chat-completions client (D-013). The only module that talks to the network.

Safety settings sent with every request:
- `provider.require_parameters`: only route to providers that honour tools/response_format,
  so a silent downgrade cannot turn structured output into free text.
- `provider.data_collection = "deny"`: do not route to providers that may train on prompts.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from aushadhi_relay.llm.client import LLMError
from aushadhi_relay.llm.types import LLMRequest, LLMResponse, Message, Role, ToolCall, Usage


def _wire_message(m: Message) -> dict[str, Any]:
    out: dict[str, Any] = {"role": m.role.value, "content": m.content}
    if m.tool_calls:
        out["tool_calls"] = [
            {
                "id": c.id,
                "type": "function",
                "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
            }
            for c in m.tool_calls
        ]
    if m.role is Role.TOOL:
        out["tool_call_id"] = m.tool_call_id
    return out


def build_payload(req: LLMRequest) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": req.model,
        "messages": [_wire_message(m) for m in req.messages],
        "max_tokens": req.max_tokens,
        "usage": {"include": True},
        "provider": {"require_parameters": True, "data_collection": "deny"},
    }
    if req.temperature is not None:
        body["temperature"] = req.temperature
    if req.tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            }
            for t in req.tools
        ]
    if req.response_schema is not None:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "answer", "strict": True, "schema": req.response_schema},
        }
    return body


def _rejects_schema_with_tools(r: httpx.Response, req: LLMRequest) -> bool:
    return (
        r.status_code == 400
        and bool(req.tools)
        and req.response_schema is not None
        and "response_format" in r.text
    )


class OpenRouterClient:
    def __init__(
        self,
        api_key: str | None,
        *,
        base_url: str = "https://openrouter.ai/api/v1",
        transport: httpx.BaseTransport | None = None,
        timeout: float = 60.0,
    ) -> None:
        # In the managed sandbox the network proxy injects the real key; elsewhere it is required.
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        headers["X-Title"] = "Aushadhi Relay"
        self._http = httpx.Client(
            base_url=base_url, headers=headers, transport=transport, timeout=timeout
        )

    def complete(self, request: LLMRequest) -> LLMResponse:
        r = self._post(build_payload(request))
        if _rejects_schema_with_tools(r, request):
            # Some models accept tools or a JSON schema but not both at once. The agent runtime
            # validates every answer against the schema itself (with one repair round), so the
            # provider-side constraint is a convenience, not a safety property: retry without it.
            payload = build_payload(request)
            payload.pop("response_format", None)
            r = self._post(payload)
        if r.status_code != 200:
            raise LLMError(f"OpenRouter returned {r.status_code}: {r.text[:300]}")
        data = r.json()
        if "error" in data:
            raise LLMError(f"provider error: {str(data['error'])[:300]}")
        try:
            choice = data["choices"][0]["message"]
            calls = tuple(
                ToolCall(
                    id=c["id"],
                    name=c["function"]["name"],
                    arguments=json.loads(c["function"]["arguments"] or "{}"),
                )
                for c in (choice.get("tool_calls") or [])
            )
            usage = data.get("usage") or {}
            return LLMResponse(
                content=choice.get("content"),
                tool_calls=calls,
                usage=Usage(
                    prompt_tokens=int(usage.get("prompt_tokens", 0)),
                    completion_tokens=int(usage.get("completion_tokens", 0)),
                    cost_usd=float(usage.get("cost", 0.0)),
                ),
                model=str(data.get("model", request.model)),
                provider_id=str(data.get("id", "")),
            )
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            raise LLMError(f"unusable reply: {exc}") from exc

    def _post(self, payload: dict[str, Any]) -> httpx.Response:
        try:
            return self._http.post("/chat/completions", json=payload)
        except httpx.HTTPError as exc:
            raise LLMError(f"network error: {exc}") from exc

    def close(self) -> None:
        self._http.close()
