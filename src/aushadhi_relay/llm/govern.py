"""Budget cap and call log. Every call is logged; only live calls count against the cap.

Order of wrapping (outside in): Logged -> Recording/Replay -> Budgeted -> OpenRouter.
A cassette hit therefore never reaches the budget check, so replays work even at zero budget.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from importlib import resources
from typing import Any, Protocol

from pydantic import BaseModel

from aushadhi_relay.llm.cassette import request_key
from aushadhi_relay.llm.client import BudgetExceeded, LLMClient, LLMError
from aushadhi_relay.llm.types import LLMRequest, LLMResponse


class CallRecord(BaseModel):
    case_id: str | None
    agent: str
    model: str
    request_hash: str
    request: dict[str, Any]
    response: dict[str, Any] | None
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    cached: bool
    ok: bool
    error: str | None
    at: datetime


class CallLog(Protocol):
    def record(self, entry: CallRecord) -> None: ...
    def live_spend_usd(self) -> float: ...


class MemoryCallLog:
    def __init__(self) -> None:
        self.entries: list[CallRecord] = []

    def record(self, entry: CallRecord) -> None:
        self.entries.append(entry)

    def live_spend_usd(self) -> float:
        return sum(e.cost_usd for e in self.entries if not e.cached)


def load_prices() -> dict[str, tuple[float, float]]:
    raw = json.loads(
        resources.files("aushadhi_relay.llm").joinpath("prices.json").read_text("utf-8")
    )
    return {m: (p["in"], p["out"]) for m, p in raw["models"].items()}


def worst_case_cost(req: LLMRequest, prices: dict[str, tuple[float, float]]) -> float:
    """Upper bound on one call: pessimistic token estimate for the prompt, full max_tokens out."""
    if req.model not in prices:
        raise BudgetExceeded(f"no price known for {req.model}; refusing to spend blind")
    p_in, p_out = prices[req.model]
    prompt_chars = len(json.dumps(req.model_dump(mode="json")))
    prompt_tokens = prompt_chars / 2.5  # deliberately over-counts
    return (prompt_tokens * p_in + req.max_tokens * p_out) / 1_000_000


class BudgetedClient:
    def __init__(
        self,
        inner: LLMClient,
        log: CallLog,
        cap_usd: float,
        prices: dict[str, tuple[float, float]] | None = None,
    ) -> None:
        self._inner, self._log, self._cap = inner, log, cap_usd
        self._prices = prices if prices is not None else load_prices()

    def complete(self, request: LLMRequest) -> LLMResponse:
        spent, worst = self._log.live_spend_usd(), worst_case_cost(request, self._prices)
        if spent + worst > self._cap:
            raise BudgetExceeded(
                f"budget ${self._cap:.2f}: spent ${spent:.4f}, this call could cost "
                f"${worst:.4f}; not calling"
            )
        return self._inner.complete(request)


class LoggedClient:
    """Writes a row for every call, successful or not (NFR-AUD-02)."""

    def __init__(self, inner: LLMClient, log: CallLog, clock: Callable[[], datetime]) -> None:
        self._inner, self._log, self._clock = inner, log, clock

    def complete(self, request: LLMRequest) -> LLMResponse:
        base: dict[str, Any] = {
            "case_id": request.case_id,
            "agent": request.agent,
            "model": request.model,
            "request_hash": request_key(request),
            "request": request.model_dump(mode="json"),
            "at": self._clock(),
        }
        try:
            resp = self._inner.complete(request)
        except LLMError as exc:
            self._log.record(
                CallRecord(
                    **base,
                    response=None,
                    prompt_tokens=0,
                    completion_tokens=0,
                    cost_usd=0.0,
                    cached=False,
                    ok=False,
                    error=f"{type(exc).__name__}: {exc}"[:500],
                )
            )
            raise
        self._log.record(
            CallRecord(
                **base,
                response=resp.model_dump(mode="json"),
                prompt_tokens=resp.usage.prompt_tokens,
                completion_tokens=resp.usage.completion_tokens,
                cost_usd=0.0 if resp.cached else resp.usage.cost_usd,
                cached=resp.cached,
                ok=True,
                error=None,
            )
        )
        return resp
