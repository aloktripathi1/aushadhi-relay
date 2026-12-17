"""The Langfuse backend (D-060). Imported only when tracing is switched on.

Two rules shape this file. First, nothing here may raise into the code being traced: every SDK
call is guarded, and after a few failures the tracer switches itself off for the process.
Exceptions raised by the traced code pass through untouched. Second, in `shallow` depth no
free text leaves the process: only the trace, agent spans, structure, counts and scores.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import TYPE_CHECKING, Any, Literal

from aushadhi_relay.observability.tracing import (
    _NO_SPAN,
    Depth,
    Handle,
    Kind,
    ScoreValue,
)

if TYPE_CHECKING:  # the SDK is an optional extra: never imported at module load
    from langfuse import Langfuse

log = logging.getLogger("aushadhi.tracing")

CONTENT_LIMIT = 30_000  # characters of one prompt, answer or tool result sent in `full` depth
_AS_TYPE: dict[str, str] = {
    "run": "span",
    "agent": "agent",
    "tool": "tool",
    "generation": "generation",
}


class LangfuseTracer:
    enabled = True

    def __init__(self, client: Langfuse, depth: Depth = "full", *, max_failures: int = 3) -> None:
        self._client = client
        self.depth: Depth = depth
        self._max_failures = max_failures
        self._failures = 0
        self._disabled = False

    # ------------------------------------------------------------------ failure handling
    def _fail(self, where: str, exc: BaseException) -> None:
        self._failures += 1
        log.warning("tracing %s failed (%s); the run is unaffected", where, type(exc).__name__)
        if self._failures >= self._max_failures and not self._disabled:
            self._disabled = True
            log.warning("tracing switched off for this process after %d failures", self._failures)

    @property
    def active(self) -> bool:
        return not self._disabled

    # ------------------------------------------------------------------ content policy
    def clip(self, value: Any) -> Any:
        """Free text and structured payloads: dropped in shallow depth, bounded in full depth."""
        if value is None or self.depth == "shallow":
            return None
        try:
            text = json.dumps(value, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            text = str(value)
        if len(text) <= CONTENT_LIMIT:
            return value
        return text[:CONTENT_LIMIT] + f"...[truncated {len(text) - CONTENT_LIMIT} characters]"

    def status(self, message: str | None) -> str | None:
        if message is None:
            return None
        if self.depth == "full":
            return message[:500]
        return message.split(":", 1)[0][:80]  # the exception's name, never its text

    # ------------------------------------------------------------------ the Tracer interface
    def run(
        self,
        *,
        name: str,
        session_id: str,
        tags: Sequence[str],
        metadata: dict[str, str],
        input: Any = None,
    ) -> AbstractContextManager[Handle]:
        return self._run(name, session_id, list(tags), metadata, input)

    def observe(self, kind: Kind, name: str, **fields: Any) -> AbstractContextManager[Handle]:
        if self._disabled or (kind != "agent" and self.depth == "shallow"):
            return _NO_SPAN
        return self._observation(_AS_TYPE[kind], name, fields)

    def flush(self, timeout: float = 5.0) -> None:
        """Send what is buffered, but never wait longer than `timeout` for an unreachable server."""
        if self._disabled:
            return

        def _flush() -> None:
            try:
                self._client.flush()
            except Exception as exc:
                self._fail("flush", exc)

        worker = threading.Thread(target=_flush, name="langfuse-flush", daemon=True)
        worker.start()
        worker.join(timeout)
        if worker.is_alive():
            log.warning("tracing flush gave up after %.1fs", timeout)

    # ------------------------------------------------------------------ internals
    @contextmanager
    def _run(
        self, name: str, session_id: str, tags: list[str], metadata: dict[str, str], input: Any
    ) -> Iterator[Handle]:
        with (
            self._observation("span", name, {"input": input}) as handle,
            self._propagated(name, session_id, tags, metadata),
        ):
            yield handle

    @contextmanager
    def _propagated(
        self, name: str, session_id: str, tags: list[str], metadata: dict[str, str]
    ) -> Iterator[None]:
        cm: AbstractContextManager[Any] | None = None
        if not self._disabled:
            try:
                from langfuse import propagate_attributes

                cm = propagate_attributes(
                    trace_name=name, session_id=session_id[:200], tags=tags, metadata=metadata
                )
                cm.__enter__()
            except Exception as exc:
                self._fail("propagate", exc)
                cm = None
        try:
            yield
        finally:
            if cm is not None:
                try:
                    cm.__exit__(None, None, None)
                except Exception as exc:
                    self._fail("propagate-exit", exc)

    @contextmanager
    def _observation(self, as_type: str, name: str, fields: dict[str, Any]) -> Iterator[Handle]:
        handle = _LangfuseHandle(self, None)
        cm: AbstractContextManager[Any] | None = None
        if not self._disabled:
            try:
                kwargs = self._creation_kwargs(fields)
                cm = self._client.start_as_current_observation(
                    as_type=as_type,  # type: ignore[call-overload]
                    name=name,
                    **kwargs,
                )
                handle = _LangfuseHandle(self, cm.__enter__())
            except Exception as exc:
                self._fail("start", exc)
                cm = None
        try:
            yield handle
        except BaseException as exc:
            handle.update(level="ERROR", status_message=f"{type(exc).__name__}: {exc}")
            raise
        finally:
            if cm is not None:
                try:
                    cm.__exit__(None, None, None)
                except Exception as exc:
                    self._fail("end", exc)

    def _creation_kwargs(self, fields: dict[str, Any]) -> dict[str, Any]:
        kwargs: dict[str, Any] = {}
        if (value := self.clip(fields.get("input"))) is not None:
            kwargs["input"] = value
        if fields.get("metadata"):
            kwargs["metadata"] = fields["metadata"]
        if fields.get("model"):
            kwargs["model"] = fields["model"]
        if fields.get("model_parameters"):
            kwargs["model_parameters"] = fields["model_parameters"]
        return kwargs


class _LangfuseHandle:
    def __init__(self, tracer: LangfuseTracer, observation: Any | None) -> None:
        self._t, self._obs = tracer, observation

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
    ) -> None:
        if self._obs is None or not self._t.active:
            return
        kwargs: dict[str, Any] = {}
        if (value := self._t.clip(input)) is not None:
            kwargs["input"] = value
        if (value := self._t.clip(output)) is not None:
            kwargs["output"] = value
        if metadata:
            kwargs["metadata"] = metadata
        if level is not None:
            kwargs["level"] = level
        if (message := self._t.status(status_message)) is not None:
            kwargs["status_message"] = message
        if model:
            kwargs["model"] = model
        if usage:
            kwargs["usage_details"] = usage
        if cost is not None:  # always explicit, so Langfuse never infers a price for a replay
            kwargs["cost_details"] = {"total": cost}
        if not kwargs:
            return
        try:
            self._obs.update(**kwargs)
        except Exception as exc:
            self._t._fail("update", exc)

    def score(self, name: str, value: ScoreValue, *, comment: str | None = None) -> None:
        if self._obs is None or not self._t.active:
            return
        data_type: Literal["BOOLEAN", "NUMERIC", "CATEGORICAL"]
        sent: float | str
        if isinstance(value, bool):
            data_type, sent = "BOOLEAN", float(value)
        elif isinstance(value, str):
            data_type, sent = "CATEGORICAL", value
        else:
            data_type, sent = "NUMERIC", float(value)
        try:
            self._obs.score_trace(
                name=name, value=sent, data_type=data_type, comment=(comment or None)
            )
        except Exception as exc:
            self._t._fail("score", exc)
