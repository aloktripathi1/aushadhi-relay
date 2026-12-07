"""The orchestrator: the only component that writes case events (architecture section 3).

Whoever asks (a rule, a person, later an LLM agent), every action goes through `_commit`,
which calls `decide`. Quantities, eligibility and approver come from deterministic code; a plan
submitted here is re-verified here, so a caller cannot claim it was already verified.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar, Protocol

from sqlalchemy.orm import Session

from aushadhi_relay.cases.approvals import required_approver
from aushadhi_relay.cases.machine import apply, decide, open_event
from aushadhi_relay.cases.model import (
    SYSTEM_ACTOR,
    Action,
    Actor,
    ActorKind,
    Case,
    CaseEvent,
    CaseState,
)
from aushadhi_relay.core import CasePlan, ResolutionOption, plan_case, verify_option
from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.db.case_store import CaseStore
from aushadhi_relay.db.inputs import load_case_inputs
from aushadhi_relay.domain import Classification
from aushadhi_relay.domain.text import plain
from aushadhi_relay.policy import Policy


@dataclass(frozen=True)
class Annotation:
    """Commentary an automation hook wants recorded (never a decision)."""

    actor: Actor
    payload: dict[str, Any]
    reason: str = ""
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Finding:
    root_cause: str | None  # None: the hook failed and the rules' cause stands
    notes: list[Annotation] = field(default_factory=list)


@dataclass(frozen=True)
class Choice:
    option_id: str | None  # None: the hook failed and the rules' first option stands
    notes: list[Annotation] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)  # recorded on the plan event


class AutomationHooks(Protocol):
    """Where LLM agents plug in. They can annotate and choose among verified options only.

    A hook that fails returns `None` fields plus an explanatory annotation: the case then
    proceeds on the deterministic rules (graceful degradation, D-006).
    """

    def investigate(self, case: Case, inputs: CaseInputs, plan: CasePlan) -> Finding: ...

    def choose(
        self, case: Case, inputs: CaseInputs, plan: CasePlan, options: list[ResolutionOption]
    ) -> Choice: ...

    def brief(self, case: Case, inputs: CaseInputs, facts: dict[str, Any]) -> list[Annotation]: ...


InputsLoader = Callable[[str, str, datetime], CaseInputs]
Observer = Callable[[Case, CaseEvent], None]

# States where the machine itself has nothing more to do: a person (or time) must act.
WAITING_ON_PEOPLE = frozenset(
    {
        CaseState.NEEDS_VERIFICATION,
        CaseState.AWAITING_APPROVAL,
        CaseState.APPROVED,
        CaseState.DISPATCHED,
        CaseState.IN_TRANSIT,
        CaseState.ESCALATED,
    }
)
_RETURNS_TO_PLANNER = (Action.REJECT, Action.MODIFY, Action.REQUEST_INFO)


class CaseService:
    def __init__(
        self,
        session: Session,
        policy: Policy,
        loader: InputsLoader | None = None,
        observers: Sequence[Observer] = (),
        hooks: AutomationHooks | None = None,
    ) -> None:
        self._hooks = hooks
        self._session = session
        self._store = CaseStore(session)
        self._policy = policy
        self._observers = tuple(observers)  # e.g. Field Chat; run in the same transaction
        self._load: InputsLoader = loader or (
            lambda recipient, medicine, now: load_case_inputs(session, recipient, medicine, now)
        )

    @property
    def session(self) -> Session:
        return self._session

    @property
    def store(self) -> CaseStore:
        return self._store

    @property
    def rule_version(self) -> str:
        return f"{self._policy.policy_id}@{self._policy.version}"

    # ------------------------------------------------------------------ opening
    def detect(
        self, recipient_id: str, medicine_id: str, now: datetime, actor: Actor = SYSTEM_ACTOR
    ) -> Case | None:
        """Open a case for a shortage, or return the live one, or None if there is no shortage."""
        if (live := self._store.live_case_for(recipient_id, medicine_id)) is not None:
            return live
        inputs = self._load(recipient_id, medicine_id, now)
        plan = plan_case(inputs, self._policy)
        if plan.assessment.classification is Classification.NO_SHORTAGE:
            return None
        case_id = (
            "case-"
            + hashlib.sha256(
                f"{recipient_id}|{medicine_id}|{now.isoformat()}".encode()
            ).hexdigest()[:12]
        )
        event = open_event(
            case_id,
            recipient_id,
            medicine_id,
            now,
            urgency=plan.assessment.urgency,
            need_qty=plan.assessment.need_qty,
            actor=actor,
            rule_version=self.rule_version,
        )
        event = event.model_copy(
            update={
                "payload": {
                    **event.payload,
                    "classification": plan.assessment.classification.value,
                    "calc": plan.assessment.calc,
                    "issues": [i.value for i in plan.assessment.issues],
                }
            }
        )
        case = apply(None, event)
        self._store.create(case, event)
        self._notify(case, event)
        return case

    # ------------------------------------------------------------------ any actor, one gate
    def act(
        self,
        case_id: str,
        action: Action,
        actor: Actor,
        now: datetime,
        *,
        reason: str = "",
        payload: Mapping[str, Any] | None = None,
        evidence_refs: Sequence[str] = (),
    ) -> Case:
        case = self._store.get(case_id)
        data = dict(payload or {})
        if action in _RETURNS_TO_PLANNER:
            data.setdefault("option_id", case.plan_option_id)  # remember what was turned down
        event = decide(
            case,
            action,
            actor,
            now,
            reason=reason,
            payload=data,
            evidence_refs=evidence_refs,
            rule_version=self.rule_version,
        )
        return self._commit(case, event)

    def annotate(self, case_id: str, note: Annotation, now: datetime) -> Case:
        return self.act(
            case_id,
            Action.ANNOTATE,
            note.actor,
            now,
            reason=note.reason,
            payload=note.payload,
            evidence_refs=note.evidence_refs,
        )

    def _annotate_all(self, case: Case, notes: Sequence[Annotation], now: datetime) -> Case:
        for note in notes:
            case = self.annotate(case.case_id, note, now)
        return case

    def _commit(self, before: Case, event: CaseEvent) -> Case:
        after = apply(before, event)
        self._store.append(before, event, after)
        self._notify(after, event)
        return after

    def _notify(self, case: Case, event: CaseEvent) -> None:
        for observer in self._observers:
            observer(case, event)

    def submit_plan(
        self,
        case_id: str,
        option: ResolutionOption,
        actor: Actor,
        now: datetime,
        extra: Mapping[str, Any] | None = None,
    ) -> Case:
        """Verify `option` independently, name its approver, and put it before a human.

        The verifier result and approver are computed here, never accepted from the caller.
        """
        case = self._store.get(case_id)
        inputs = self._load(case.recipient_id, case.medicine_id, now)
        violations = verify_option(option, inputs, self._policy)
        approver = required_approver(option, inputs, self._policy)
        payload: dict[str, Any] = {
            "option_id": option.option_id,
            "kind": option.kind.value,
            "total_qty": option.total_qty,
            "need_qty": option.need_qty,
            "source_ids": list(option.source_ids),
            "lines": [
                {
                    "source_id": ln.source_id,
                    "batch_no": ln.batch_no,
                    "quantity": ln.quantity,
                    "expiry": ln.expiry.isoformat(),
                }
                for ln in option.lines
            ],
            "requires_verification": list(option.requires_verification),
            "tradeoffs": list(option.tradeoffs),
            "verifier_violations": [v.code.value for v in violations],
            "required_approver": approver.role.value,
            "approver_rule_id": approver.rule_id,
            "approver_rule": approver.description,
        }
        for key, value in (extra or {}).items():  # who chose it and why: never overrides facts
            payload.setdefault(key, value)
        refs = [f"stock:{ln.source_id}:{ln.batch_no}" for ln in option.lines]
        return self.act(
            case_id, Action.SUBMIT_PLAN, actor, now, payload=payload, evidence_refs=refs
        )

    def confirm_receipt(
        self, case_id: str, actor: Actor, lines: Sequence[Mapping[str, Any]], now: datetime
    ) -> Case:
        total = sum(int(ln["quantity"]) for ln in lines)
        self.act(
            case_id,
            Action.CONFIRM_RECEIPT,
            actor,
            now,
            payload={"lines": [dict(ln) for ln in lines], "received_qty": total},
        )
        return self.advance(case_id, now)

    # ------------------------------------------------------------------ automation
    def advance(self, case_id: str, now: datetime, actor: Actor = SYSTEM_ACTOR) -> Case:
        """Run every automatic step until a person has to act or the case ends."""
        case = self._store.get(case_id)
        for _ in range(64):  # a bound: no case may spin forever
            if case.is_terminal or case.state in WAITING_ON_PEOPLE:
                return case
            case = self._step(case, now, actor)
        raise RuntimeError(f"case {case_id} did not settle in 64 steps")  # pragma: no cover

    def _step(self, case: Case, now: datetime, actor: Actor) -> Case:
        """One automatic transition. Each state has exactly one handler (see `_STEPS`)."""
        handler = self._STEPS.get(case.state)
        if handler is None:
            raise AssertionError(f"no automatic step from {case.state}")  # pragma: no cover
        inputs = self._load(case.recipient_id, case.medicine_id, now)
        return handler(self, case, inputs, plan_case(inputs, self._policy), actor, now)

    def _step_detected(
        self, case: Case, inputs: CaseInputs, plan: CasePlan, actor: Actor, now: datetime
    ) -> Case:
        verdict = plan.assessment.classification
        if verdict is Classification.NO_SHORTAGE:
            reason = "evidence no longer shows a shortage; facility should confirm"
            return self.act(case.case_id, Action.FLAG_FOR_VERIFICATION, actor, now, reason=reason)
        if verdict is Classification.ALERT_NEEDS_VERIFICATION:
            return self.act(
                case.case_id,
                Action.FLAG_FOR_VERIFICATION,
                actor,
                now,
                reason="stock data is stale or inconsistent; the facility must confirm",
                payload={"issues": [i.value for i in plan.issues]},
            )
        return self.act(case.case_id, Action.CONFIRM_SHORTAGE, actor, now)

    def _step_triaged(
        self, case: Case, inputs: CaseInputs, plan: CasePlan, actor: Actor, now: datetime
    ) -> Case:
        return self.act(case.case_id, Action.BEGIN_INVESTIGATION, actor, now)

    def _step_investigating(
        self, case: Case, inputs: CaseInputs, plan: CasePlan, actor: Actor, now: datetime
    ) -> Case:
        rc = plan.root_cause
        finding = Finding(None)
        if self._hooks is not None:
            finding = self._hooks.investigate(case, inputs, plan)
            case = self._annotate_all(case, finding.notes, now)
        return self.act(
            case.case_id,
            Action.RECORD_FINDINGS,
            actor,
            now,
            payload={
                "root_cause": finding.root_cause or rc.primary.value,
                "rules_root_cause": rc.primary.value,
                "root_cause_by": "agent" if finding.root_cause else "rules",
                "findings": [
                    {"cause": f.cause.value, "evidence": list(f.evidence)} for f in rc.findings
                ],
            },
        )

    def _step_sourcing(
        self, case: Case, inputs: CaseInputs, plan: CasePlan, actor: Actor, now: datetime
    ) -> Case:
        if not self._untried(case, plan):
            reason = "no source can safely give stock"
            return self.act(case.case_id, Action.NO_FEASIBLE_SOURCE, actor, now, reason=reason)
        sources = [
            {
                "facility_id": s.facility.id,
                "eligibility": s.eligibility.value,
                "transferable_qty": s.transferable_qty,
                "issues": [i.value for i in s.issues],
                "calc": s.calc,
            }
            for s in plan.sources
        ]
        return self.act(
            case.case_id, Action.SOURCES_FOUND, actor, now, payload={"sources": sources}
        )

    def _step_planning(
        self, case: Case, inputs: CaseInputs, plan: CasePlan, actor: Actor, now: datetime
    ) -> Case:
        untried = self._untried(case, plan)
        if not untried:  # pragma: no cover  (guarded by SOURCING / REPLANNING)
            return self.act(case.case_id, Action.OPTIONS_EXHAUSTED, actor, now)
        return self._plan_step(case, inputs, plan, untried, actor, now)

    def _step_replanning(
        self, case: Case, inputs: CaseInputs, plan: CasePlan, actor: Actor, now: datetime
    ) -> Case:
        if self._untried(case, plan):
            return self.act(case.case_id, Action.REPLAN, actor, now)
        reason = "every verified option has been tried or turned down"
        return self.act(case.case_id, Action.OPTIONS_EXHAUSTED, actor, now, reason=reason)

    def _step_received(
        self, case: Case, inputs: CaseInputs, plan: CasePlan, actor: Actor, now: datetime
    ) -> Case:
        return self.act(case.case_id, Action.RECONCILE, actor, now)

    def _step_reconciled(
        self, case: Case, inputs: CaseInputs, plan: CasePlan, actor: Actor, now: datetime
    ) -> Case:
        if case.received_qty is not None and case.received_qty >= case.plan_qty:
            return self.act(case.case_id, Action.RESOLVE, actor, now)
        reason = "received less than the approved quantity"
        return self.act(case.case_id, Action.RECEIPT_SHORT, actor, now, reason=reason)

    _STEPS: ClassVar[dict[CaseState, Callable[..., Case]]] = {
        CaseState.DETECTED: _step_detected,
        CaseState.TRIAGED: _step_triaged,
        CaseState.INVESTIGATING: _step_investigating,
        CaseState.SOURCING: _step_sourcing,
        CaseState.PLANNING: _step_planning,
        CaseState.REPLANNING: _step_replanning,
        CaseState.RECEIVED: _step_received,
        CaseState.RECONCILED: _step_reconciled,
    }

    def _plan_step(
        self,
        case: Case,
        inputs: CaseInputs,
        plan: CasePlan,
        options: list[ResolutionOption],
        actor: Actor,
        now: datetime,
    ) -> Case:
        chosen, extra, submitter = options[0], {}, actor
        if self._hooks is not None:
            choice = self._hooks.choose(case, inputs, plan, options)
            case = self._annotate_all(case, choice.notes, now)
            by_id = {o.option_id: o for o in options}
            if choice.option_id in by_id:  # only ever one of the verified, untried options
                chosen, extra = by_id[choice.option_id], dict(choice.extra)
                submitter = next(
                    (n.actor for n in choice.notes if n.actor.kind is ActorKind.AGENT), actor
                )
        case = self.submit_plan(case.case_id, chosen, submitter, now, extra)
        if self._hooks is not None:
            facts = self._briefing_facts(case, inputs, plan, chosen)
            case = self._annotate_all(case, self._hooks.brief(case, inputs, facts), now)
        return case

    def _briefing_facts(
        self, case: Case, inputs: CaseInputs, plan: CasePlan, option: ResolutionOption
    ) -> dict[str, Any]:
        names = {fid: plain(f.name) for fid, f in inputs.facilities.items()}  # staff-entered text
        cover = plan.assessment.reported_cover_days
        return {
            "medicine": plain(inputs.medicine.name),
            "recipient": plain(inputs.recipient.name),
            "units": option.total_qty,
            "need": option.need_qty,
            "cover_days": "unknown" if cover is None else f"{cover:.1f}",
            "sources": ", ".join(names.get(s, s) for s in option.source_ids),
            "rule": case.approver_rule_id or "",
            "approver": case.required_approver.value if case.required_approver else "",
        }

    def _untried(self, case: Case, plan: CasePlan) -> list[ResolutionOption]:
        """Verified options not yet put before an approver, best first."""
        tried = {
            e.payload["option_id"]
            for e in self._store.events(case.case_id)
            if e.action is Action.SUBMIT_PLAN
        }
        return [o for o in plan.options if o.option_id not in tried and o.total_qty > 0]
