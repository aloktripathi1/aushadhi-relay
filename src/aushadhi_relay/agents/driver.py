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
from aushadhi_relay.observability import Handle, span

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


def _failure_kind(reason: str) -> str:
    """A short, text-free label for why an agent gave up (safe to send at every trace depth)."""
    for needle, kind in (
        ("BudgetExceeded", "budget"),
        ("CassetteMiss", "cassette_miss"),
        ("LLMError", "provider_error"),
        ("unusable answer", "unusable_answer"),
        ("no final answer", "step_limit"),
        ("neither a tool call", "empty_reply"),
    ):
        if needle in reason:
            return kind
    return "other"


def _fell_back(sp: Handle, reason: str) -> None:
    sp.update(
        level="WARNING",
        metadata={"fell_back_to_rules": True, "failure_kind": _failure_kind(reason)},
        output={"fallback_reason": reason[:600]},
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
        with span(
            "agent",
            "investigator",
            input={
                "recipient": inputs.recipient.id,
                "medicine": inputs.medicine.id,
                "rules_root_cause": plan.root_cause.primary.value,
            },
            metadata={"agent": "investigator", "engine": self._engine},
        ) as sp:
            return self._investigate(case, inputs, plan, sp)

    def _investigate(self, case: Case, inputs: CaseInputs, plan: CasePlan, sp: Handle) -> Finding:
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
            _fell_back(sp, str(exc))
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
        sp.update(
            model=model,
            metadata={
                "fell_back_to_rules": False,
                "steps": run.steps,
                "tool_calls": run.tool_calls,
                "root_cause": out.root_cause.value,
                "rules_root_cause": rules_cause,
                "confidence": out.confidence,
                "adopted": trusted,
            },
            output={
                "summary": out.summary,
                "evidence": [e.model_dump() for e in out.evidence],
                "data_issues": out.data_issues,
            },
        )
        return Finding(out.root_cause.value if trusted else None, [note])

    # ------------------------------------------------------------ planner
    def choose(
        self, case: Case, inputs: CaseInputs, plan: CasePlan, options: list[ResolutionOption]
    ) -> Choice:
        if len(options) < 2:
            return Choice(None)  # nothing to choose between: do not spend a call
        with span(
            "agent",
            "planner",
            input={
                "options": [o.option_id for o in options],
                "cause": plan.root_cause.primary.value,
            },
            metadata={"agent": "planner", "n_options": len(options)},
        ) as sp:
            return self._choose(case, inputs, plan, options, sp)

    def _choose(
        self,
        case: Case,
        inputs: CaseInputs,
        plan: CasePlan,
        options: list[ResolutionOption],
        sp: Handle,
    ) -> Choice:
        cause = plan.root_cause.primary.value
        try:
            run, model = self._run(
                lambda m: choose_option(
                    self._client, m, inputs, options, cause, case_id=case.case_id
                )
            )
        except AgentFailure as exc:
            _fell_back(sp, str(exc))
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
        sp.update(
            model=model,
            metadata={
                "fell_back_to_rules": False,
                "steps": run.steps,
                "tool_calls": run.tool_calls,
                "chosen_rank": rank,
                "kept_rules_first_choice": rank == 1,
            },
            output={
                "chosen_option_id": out.chosen_option_id,
                "rationale": out.rationale,
                "concerns": out.concerns,
                "evidence": [e.model_dump() for e in out.evidence],
            },
        )
        return Choice(out.chosen_option_id, [note], {"planner": record})

    # ------------------------------------------------------------ communicator
    def brief(self, case: Case, inputs: CaseInputs, facts: dict[str, Any]) -> list[Annotation]:
        with span(
            "agent",
            "communicator",
            input={"facts": facts},
            metadata={"agent": "communicator"},
        ) as sp:
            return self._brief(case, inputs, facts, sp)

    def _brief(
        self, case: Case, inputs: CaseInputs, facts: dict[str, Any], sp: Handle
    ) -> list[Annotation]:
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
            _fell_back(sp, str(exc))
        sp.update(
            model=model,
            metadata={"source": source, "fell_back_to_rules": source != "agent"},
            output=briefing.model_dump(),
        )
        actor = agent_actor("communicator") if source == "agent" else SYSTEM_ACTOR
        notes.append(
            Annotation(
                actor,
                {"kind": "briefing", "source": source, "model": model, **briefing.model_dump()},
                reason="briefing for the approver",
            )
        )
        return notes
