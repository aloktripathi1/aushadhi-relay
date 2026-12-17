"""A recording tracer for tests: keeps every span, update and score so tests can read the tree."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field
from typing import Any

from aushadhi_relay.observability.tracing import NULL_HANDLE, Depth, Handle, Kind


@dataclass
class Rec:
    kind: str
    name: str
    depth: int
    fields: dict[str, Any]
    updates: list[dict[str, Any]] = field(default_factory=list)
    scores: list[tuple[str, Any, str | None]] = field(default_factory=list)
    failed_with: str | None = None

    def merged(self, key: str) -> Any:
        """The last value set for `key`, from creation or any update."""
        value = self.fields.get(key)
        for u in self.updates:
            if u.get(key) is not None:
                value = u[key]
        return value


class _Handle:
    def __init__(self, rec: Rec) -> None:
        self._rec = rec

    def update(self, **kw: Any) -> None:
        self._rec.updates.append({k: v for k, v in kw.items() if v is not None})

    def score(self, name: str, value: Any, *, comment: str | None = None) -> None:
        self._rec.scores.append((name, value, comment))


class FakeTracer:
    """Honours the depth contract the real tracer has: shallow drops tool and model spans."""

    enabled = True

    def __init__(self, depth: Depth = "full") -> None:
        self.depth: Depth = depth
        self.spans: list[Rec] = []
        self.flushed = 0
        self._depth = 0

    @contextmanager
    def _span(self, kind: str, name: str, fields: dict[str, Any]) -> Iterator[Handle]:
        rec = Rec(kind, name, self._depth, fields)
        self.spans.append(rec)
        self._depth += 1
        try:
            yield _Handle(rec)
        except BaseException as exc:
            rec.failed_with = type(exc).__name__
            raise
        finally:
            self._depth -= 1

    def run(
        self,
        *,
        name: str,
        session_id: str,
        tags: Sequence[str],
        metadata: dict[str, str],
        input: Any = None,
    ) -> AbstractContextManager[Handle]:
        fields = {
            "session_id": session_id,
            "tags": list(tags),
            "metadata": metadata,
            "input": input,
        }
        return self._span("run", name, fields)

    def observe(self, kind: Kind, name: str, **fields: Any) -> AbstractContextManager[Handle]:
        if kind != "agent" and self.depth == "shallow":
            return nullcontext(NULL_HANDLE)
        return self._span(kind, name, fields)

    def flush(self, timeout: float = 5.0) -> None:
        self.flushed += 1

    # ------------------------------------------------------------------ reading
    def of(self, kind: str) -> list[Rec]:
        return [s for s in self.spans if s.kind == kind]

    def root(self) -> Rec:
        (root,) = self.of("run")
        return root

    def scores(self) -> dict[str, Any]:
        return {name: value for name, value, _ in self.root().scores}
