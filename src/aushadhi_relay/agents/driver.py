"""Plugs the three agents into `CaseService` as automation hooks.

Every failure (provider down, budget spent, bad JSON, invented evidence) is caught here and
recorded as an `agent_fallback` annotation; the case then continues on the deterministic rules.
The agents can annotate and choose among already-verified options, nothing else.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from aushadhi_relay.agents.communicator import Briefing, draft_briefing, template_briefing
from aushadhi_relay.agents.investigator import Investigation, investigate
from aushadhi_relay.agents.planner import PlanChoice, choose_option
from aushadhi_relay.agents.runtime import AgentFailure, AgentRun, tool_trace
from aushadhi_relay.cases import SYSTEM_ACTOR, Actor, ActorKind, Case
from aushadhi_relay.cases.service import Annotation, Choice, Finding
from aushadhi_relay.core import CasePlan, ResolutionOption
from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.llm import LLMClient

MIN_CONFIDENCE = 0.5  # below this, an agent's root cause is shown but not recorded as the finding


@dataclass(frozen=True)
class AgentModels:
    primary: str = "anthropic/claude-haiku-5.5"
    fallback: str | None = "google/gemini-2.5-flash-lite"

    def order(self) -> list[str]:
        return [self.primary, *([self.fallback] if self.fallback else [])]


def agent_actor(name: str) -> Actor:
    return Actor(kind=ActorKind.AGENT, id=f"agent-{name}")


def _fallback(agent: str, why: str) -> Annotation:
    return Annotation(
        SYSTEM_ACTOR,
        {"kind": "agent_fallback", "agent": agent, "reason": why[:300]},
        reason=f"{agent} unavailable; the deterministic rules were used",
    )


class AgentHooks:
    def __init__(
        self, client: LLMClient, models: AgentModels | None = None, engine: str = "native"
    ) -> None:
        self._client = client
        self._models = models or AgentModels()
        self._engine = engine  # "native" or "langgraph": the investigator's loop only (D-042)

    def _run(self, call: Callable[[str], AgentRun[Any]]) -> tuple[AgentRun[Any], str]:
        """Try each configured model in turn; raise AgentFailure when all of them fail."""
        errors: list[str] = []
        for model in self._models.order():
            try:
                return call(model), model
            except AgentFailure as exc:
                errors.append(f"{model}: {exc}")
        raise AgentFailure("; ".join(errors))

    # ------------------------------------------------------------ investigator
    def investigate(self, case: Case, inputs: CaseInputs, plan: CasePlan) -> Finding:
        try:
            run, model = self._run(
                lambda m: investigate(
                    self._client,
                    m,
                    inputs,
                    plan.assessment,
                    case_id=case.case_id,
                    engine=self._engine,
                )
            )
        except AgentFailure as exc:
            return Finding(None, [_fallback("investigator", str(exc))])
        out: Investigation = run.output
        note = Annotation(
            agent_actor("investigator"),
            {
                "kind": "investigation",
                "root_cause": out.root_cause.value,
                "confidence": out.confidence,
                "summary": out.summary,
                "evidence": [e.model_dump() for e in out.evidence],
                "data_issues": out.data_issues,
                "model": model,
                "tool_calls": run.tool_calls,
                "trace": tool_trace(run.transcript),
            },
            reason=out.summary,
            evidence_refs=tuple(e.ref for e in out.evidence),
        )
        # The rules are the authority on structured data (D-039): the agent's cause replaces
        # theirs only where they have nothing ("unknown") or the agent read a staff note.
        rules_cause = plan.root_cause.primary.value
        cites_note = any(e.ref.startswith("note:") for e in out.evidence)
        trusted = (
            out.root_cause.value != "unknown"
            and out.confidence >= MIN_CONFIDENCE
            and (rules_cause == "unknown" or cites_note)
        )
        note.payload["adopted"] = trusted
        return Finding(out.root_cause.value if trusted else None, [note])

    # ------------------------------------------------------------ planner
    def choose(
        self, case: Case, inputs: CaseInputs, plan: CasePlan, options: list[ResolutionOption]
    ) -> Choice:
        if len(options) < 2:
            return Choice(None)  # nothing to choose between: do not spend a call
        cause = plan.root_cause.primary.value
        try:
            run, model = self._run(
                lambda m: choose_option(
                    self._client, m, inputs, options, cause, case_id=case.case_id
                )
            )
        except AgentFailure as exc:
            return Choice(None, [_fallback("planner", str(exc))])
        out: PlanChoice = run.output
        rank = next(o.rank for o in options if o.option_id == out.chosen_option_id)
        record = {
            "by": "agent-planner",
            "model": model,
            "rationale": out.rationale,
            "concerns": out.concerns,
            "evidence": [e.model_dump() for e in out.evidence],
            "rules_first_choice": options[0].option_id,
            "chosen_rank": rank,
            "options": [
                {
                    "option_id": o.option_id,
                    "rank": o.rank,
                    "units": o.total_qty,
                    "source_ids": list(o.source_ids),
                }
                for o in options
            ],
        }
        note = Annotation(
            agent_actor("planner"),
            {"kind": "plan_choice", **record, "option_id": out.chosen_option_id},
            reason=out.rationale,
            evidence_refs=tuple(e.ref for e in out.evidence),
        )
        return Choice(out.chosen_option_id, [note], {"planner": record})

    # ------------------------------------------------------------ communicator
    def brief(self, case: Case, inputs: CaseInputs, facts: dict[str, Any]) -> list[Annotation]:
        notes: list[Annotation] = []
        briefing: Briefing
        source, model = "template", None
        try:
            run, model = self._run(
                lambda m: draft_briefing(self._client, m, facts, case_id=case.case_id)
            )
            briefing, source = run.output, "agent"
        except AgentFailure as exc:
            briefing = template_briefing(facts)
            notes.append(_fallback("communicator", str(exc)))
        actor = agent_actor("communicator") if source == "agent" else SYSTEM_ACTOR
        notes.append(
            Annotation(
                actor,
                {"kind": "briefing", "source": source, "model": model, **briefing.model_dump()},
                reason="briefing for the approver",
            )
        )
        return notes
