"""Optional tracing: the interface, the no-op default, and the "active run" context (D-060).

Tracing is a second view of what the agents did. It never decides anything and never raises into
the code it watches. The rest of the system talks only to this module; the Langfuse SDK is behind
`langfuse_tracer` and is imported only when tracing is switched on.

How code finds the tracer: `traced_run` makes a run "active" through a context variable, and
`span(...)` then nests under it. Outside a traced run `span(...)` is a no-op, so tool loops, model
clients and agents carry no tracer argument and behave exactly as before when tracing is off.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Kind = Literal["agent", "tool", "generation"]
Depth = Literal["shallow", "full"]
ScoreValue = bool | int | float | str


class Handle(Protocol):
    """What the instrumented code can do with a span: add facts. All of it is best effort."""

    def update(
        self,
        *,
        input: Any = None,
        output: Any = None,
        metadata: dict[str, Any] | None = None,
        level: Literal["DEFAULT", "WARNING", "ERROR"] | None = None,
        status_message: str | None = None,
        model: str | None = None,
        usage: dict[str, int] | None = None,
        cost: float | None = None,
    ) -> None: ...

    def score(self, name: str, value: ScoreValue, *, comment: str | None = None) -> None: ...


class _NullHandle:
    def update(self, **_: Any) -> None:
        return None

    def score(self, name: str, value: ScoreValue, *, comment: str | None = None) -> None:
        return None


NULL_HANDLE: Handle = _NullHandle()
_NO_SPAN: AbstractContextManager[Handle] = nullcontext(NULL_HANDLE)


class Tracer(Protocol):
    enabled: bool
    depth: Depth

    def run(
        self,
        *,
        name: str,
        session_id: str,
        tags: Sequence[str],
        metadata: dict[str, str],
        input: Any = None,
    ) -> AbstractContextManager[Handle]: ...

    def observe(self, kind: Kind, name: str, **fields: Any) -> AbstractContextManager[Handle]: ...

    def flush(self, timeout: float = 5.0) -> None: ...


class NullTracer:
    """The default. Does nothing, imports nothing."""

    enabled = False
    depth: Depth = "shallow"

    def run(self, **_: Any) -> AbstractContextManager[Handle]:
        return _NO_SPAN

    def observe(self, kind: Kind, name: str, **fields: Any) -> AbstractContextManager[Handle]:
        return _NO_SPAN

    def flush(self, timeout: float = 5.0) -> None:
        return None


@dataclass
class RunTotals:
    """What the run spent, summed from the model calls it made (the ledger stays the authority)."""

    calls: int = 0
    replayed: int = 0
    failed: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    billed_cost_usd: float = 0.0  # what the provider charged: 0 for replays, like the ledger

    def as_metadata(self) -> dict[str, Any]:
        return {
            "llm_calls": self.calls,
            "llm_replayed": self.replayed,
            "llm_failed": self.failed,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "billed_cost_usd": round(self.billed_cost_usd, 6),
        }


@dataclass
class ActiveRun:
    tracer: Tracer
    handle: Handle
    totals: RunTotals = field(default_factory=RunTotals)
    guardrail_hits: list[str] = field(default_factory=list)


_ACTIVE: ContextVar[ActiveRun | None] = ContextVar("aushadhi_active_run", default=None)


def current_run() -> ActiveRun | None:
    return _ACTIVE.get()


@contextmanager
def traced_run(
    tracer: Tracer,
    *,
    name: str,
    session_id: str,
    tags: Sequence[str],
    metadata: dict[str, str],
    input: Any = None,
) -> Iterator[ActiveRun]:
    """Open one trace and make it the active run for everything nested inside."""
    with tracer.run(
        name=name, session_id=session_id, tags=tags, metadata=metadata, input=input
    ) as handle:
        active = ActiveRun(tracer, handle)
        token = _ACTIVE.set(active)
        try:
            yield active
        finally:
            _ACTIVE.reset(token)


def span(kind: Kind, name: str, **fields: Any) -> AbstractContextManager[Handle]:
    """A span under the active run, or a no-op when nothing is being traced."""
    active = _ACTIVE.get()
    if active is None:
        return _NO_SPAN
    return active.tracer.observe(kind, name, **fields)


def note_guardrail(code: str) -> None:
    """Record that code, not the model, stopped something (an unusable answer, an unknown tool)."""
    active = _ACTIVE.get()
    if active is not None:
        active.guardrail_hits.append(code)
