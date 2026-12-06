"""Language-model access: one interface, OpenRouter behind it, budget and cassettes around it."""

from aushadhi_relay.llm.cassette import CassetteDir, RecordingClient, ReplayClient, request_key
from aushadhi_relay.llm.client import BudgetExceeded, CassetteMiss, LLMClient, LLMError
from aushadhi_relay.llm.govern import (
    BudgetedClient,
    CallLog,
    CallRecord,
    LoggedClient,
    MemoryCallLog,
)
from aushadhi_relay.llm.openrouter import OpenRouterClient
from aushadhi_relay.llm.types import (
    LLMRequest,
    LLMResponse,
    Message,
    Role,
    ToolCall,
    ToolSpec,
    Usage,
)

__all__ = [
    "BudgetExceeded",
    "BudgetedClient",
    "CallLog",
    "CallRecord",
    "CassetteDir",
    "CassetteMiss",
    "LLMClient",
    "LLMError",
    "LLMRequest",
    "LLMResponse",
    "LoggedClient",
    "MemoryCallLog",
    "Message",
    "OpenRouterClient",
    "RecordingClient",
    "ReplayClient",
    "Role",
    "ToolCall",
    "ToolSpec",
    "Usage",
    "request_key",
]
