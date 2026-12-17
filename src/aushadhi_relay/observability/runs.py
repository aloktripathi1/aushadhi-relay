"""Wrap one automatic case run in a trace and score its outcome (D-060). Read-only on the case."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from aushadhi_relay.cases import Case, CaseEvent
from aushadhi_relay.observability.scores import run_scores
from aushadhi_relay.observability.tracing import Tracer, traced_run


def traced_advance(
    tracer: Tracer,
    advance: Callable[[], Case],
    *,
    case: Case,
    read_events: Callable[[str], list[CaseEvent]],
    tags: Sequence[str],
    metadata: dict[str, str],
) -> Case:
    """Run `advance()` inside one trace. Returns exactly what `advance()` returns and re-raises
    exactly what it raises; the trace is built from events that already exist."""
    seq_before = case.seq
    run_tags = [f"case:{case.case_id}", *tags]
    with traced_run(
        tracer,
        name="case-run",
        session_id=case.case_id,
        tags=run_tags,
        metadata=metadata,
        input={
            "case_id": case.case_id,
            "recipient_id": case.recipient_id,
            "medicine_id": case.medicine_id,
            "state": case.state.value,
        },
    ) as active:
        refused: BaseException | None = None
        final: Case | None = None
        try:
            final = advance()
            return final
        except BaseException as exc:
            refused = exc
            raise
        finally:
            _finish(active, case, final, refused, seq_before, read_events)


def _finish(
    active: Any,
    case: Case,
    final: Case | None,
    refused: BaseException | None,
    seq_before: int,
    read_events: Callable[[str], list[CaseEvent]],
) -> None:
    try:
        # After a failure the database transaction may be unusable: read only on success.
        new_events = (
            [e for e in read_events(case.case_id) if e.seq > seq_before] if refused is None else []
        )
        active.handle.update(
            output={"final_state": final.state.value if final else None},
            metadata={**active.totals.as_metadata(), "events_appended": len(new_events)},
        )
        for score in run_scores(
            new_events,
            final,
            guardrail_hits=active.guardrail_hits,
            refused=refused,
            billed_cost_usd=active.totals.billed_cost_usd,
        ):
            active.handle.score(score.name, score.value, comment=score.comment)
    except Exception:  # tracing must never change what the run does
        return
