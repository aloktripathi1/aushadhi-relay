"""Optional tracing (D-060). Importing this package never imports the Langfuse SDK."""

from aushadhi_relay.observability.client import TracedClient
from aushadhi_relay.observability.factory import (
    NULL_TRACER,
    TracingContext,
    build_tracer,
    reset_tracer_cache,
    tracing_context,
)
from aushadhi_relay.observability.runs import traced_advance
from aushadhi_relay.observability.scores import Score, run_scores
from aushadhi_relay.observability.tracing import (
    ActiveRun,
    Handle,
    NullTracer,
    Tracer,
    current_run,
    note_guardrail,
    span,
    traced_run,
)

__all__ = [
    "NULL_TRACER",
    "ActiveRun",
    "Handle",
    "NullTracer",
    "Score",
    "TracedClient",
    "Tracer",
    "TracingContext",
    "build_tracer",
    "current_run",
    "note_guardrail",
    "reset_tracer_cache",
    "run_scores",
    "span",
    "traced_advance",
    "traced_run",
    "tracing_context",
]
