"""Turn what one run did into trace scores. Read-only: it looks at events, it never writes any."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from aushadhi_relay.cases import HUMAN_ONLY_ACTIONS, Action, ActorKind, Case, CaseEvent
from aushadhi_relay.observability.tracing import ScoreValue


@dataclass(frozen=True)
class Score:
    name: str
    value: ScoreValue
    comment: str | None = None


def run_scores(
    new_events: Sequence[CaseEvent],
    final: Case | None,
    *,
    guardrail_hits: Sequence[str],
    refused: BaseException | None = None,
    billed_cost_usd: float = 0.0,
) -> list[Score]:
    """The outcome scores of one automatic run.

    `new_events` are the events this run appended. `refused` is the state-machine error that ended
    the run, if any. Nothing here reads the model's text, so it is safe at every depth.
    """
    plans = [e for e in new_events if e.action is Action.SUBMIT_PLAN]
    violations_seen = any(e.payload.get("verifier_violations") for e in plans)
    scores: list[Score] = []
    if plans or (refused is not None and "verif" in str(refused).lower()):
        scores.append(Score("verifier_passed", bool(plans) and not violations_seen))
    fell_back = [
        str(e.payload.get("agent", "?"))
        for e in new_events
        if e.action is Action.ANNOTATE and e.payload.get("kind") == "agent_fallback"
    ]
    scores.append(Score("fell_back_to_rules", bool(fell_back), ",".join(fell_back) or None))
    blocked = list(guardrail_hits)
    if refused is not None:
        blocked.append(f"state_machine:{type(refused).__name__}")
    scores.append(
        Score("blocked_by_guardrail", bool(blocked), ",".join(sorted(set(blocked))) or None)
    )
    scores.append(
        Score(
            "no_agent_decision",
            not any(
                e.action in HUMAN_ONLY_ACTIONS and e.actor.kind is not ActorKind.HUMAN
                for e in new_events
            ),
        )
    )
    if final is not None:
        scores.append(Score("final_state", final.state.value))
    scores.append(Score("llm_cost_usd", round(billed_cost_usd, 6)))
    return scores


__all__ = ["Score", "run_scores"]
