from __future__ import annotations

from typing import Protocol

from aushadhi_relay.llm.types import LLMRequest, LLMResponse


class LLMError(Exception):
    """A call failed (network, provider error, or an unusable reply)."""


class BudgetExceeded(LLMError):
    """The project's LLM spending cap would be exceeded; the call was NOT made."""


class CassetteMiss(LLMError):
    """Replay mode saw a request that was never recorded. Record it, or fix the prompt."""


class LLMClient(Protocol):
    def complete(self, request: LLMRequest) -> LLMResponse: ...
