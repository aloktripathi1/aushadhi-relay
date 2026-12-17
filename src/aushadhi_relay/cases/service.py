"""The orchestrator: the only component that writes case events (architecture section 3).

Whoever asks (a rule, a person, later an LLM agent), every action goes through `_commit`,
which calls `decide`. Quantities, eligibility and approver come from deterministic code; a plan
submitted here is re-verified here, so a caller cannot claim it was already verified.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, ClassVar, Protocol

from sqlalchemy.orm import Session

from aushadhi_relay.cases.approvals import required_approver
from aushadhi_relay.cases.deadlines import deadline_for, entered_at, reminders_sent
from aushadhi_relay.cases.machine import GuardFailed, apply, decide, open_event
from aushadhi_relay.cases.model import (
    SYSTEM_ACTOR,
    Action,
    Actor,
    ActorKind,
    Case,
    CaseEvent,
    CaseState,
)
from aushadhi_relay.cases.reconcile import reconcile
from aushadhi_relay.core import (
    CasePlan,
    OptionKind,
    ResolutionOption,
    TransferLine,
    ViolationCode,
    plan_case,
    verify_option,
)
from aushadhi_relay.core.geo import distance_km, transit_hours
from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.db.case_store import CaseStore
from aushadhi_relay.db.inputs import load_case_inputs
from aushadhi_relay.domain import Classification
from aushadhi_relay.domain.text import plain
from aushadhi_relay.observability import TracingContext, traced_advance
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


def waiting_on_a_person(case: Case) -> bool:
    """True when the machine has nothing more to do: a person (or time) must act."""
    return case.state in WAITING_ON_PEOPLE or case.held_for_discrepancy


_RETURNS_TO_PLANNER = (Action.REJECT, Action.MODIFY, Action.REQUEST_INFO)


@dataclass
class SweepReport:
    checked: int = 0
    reminded: list[tuple[str, int]] = field(default_factory=list)  # (case, level)
    advanced: list[tuple[str, str]] = field(default_factory=list)  # interrupted automatic steps
    invalidated: list[str] = field(default_factory=list)  # approved plans that no longer verify
    reopened: list[str] = field(default_factory=list)  # escalated cases with a new option
    errors: list[tuple[str, str]] = field(default_factory=list)


class CaseService:
    def __init__(
        self,
        session: Session,
        policy: Policy,
        loader: InputsLoader | None = None,
        observers: Sequence[Observer] = (),
        hooks: AutomationHooks | None = None,
        tracing: TracingContext | None = None,
    ) -> None:
        self._hooks = hooks
        self._tracing = tracing  # optional second view of automatic runs (D-060); never decides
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
        # Who may do this comes first: a stranger's request must not trigger any checking.
        decide(
            case, action, actor, now, reason=reason, payload=data, rule_version=self.rule_version
        )
        if action is Action.CONFIRM_DISPATCH and case.state is CaseState.APPROVED:
            stale = self._invalidate_if_stale(case, now)
            if stale is not None:  # the world changed since approval: nothing was dispatched
                return stale
            data = self._dispatch_details(case, data, now)
        if action is Action.NEW_OPTION and case.state is CaseState.ESCALATED:
            inputs = self._load(case.recipient_id, case.medicine_id, now)
            plan = plan_case(inputs, self._policy, credit_qty=case.credited_qty)
            if not self._untried(case, plan):
                raise GuardFailed("no new verified option exists yet; the evidence has not changed")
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
        tracing = self._tracing
        if tracing is None or self._hooks is None:  # today's path, untouched
            return self._advance(case_id, now, actor)
        return traced_advance(
            tracing.tracer,
            lambda: self._advance(case_id, now, actor),
            case=self._store.get(case_id),
            read_events=self._store.events,
            tags=tracing.tags,
            metadata=tracing.metadata,
        )

    def _advance(self, case_id: str, now: datetime, actor: Actor) -> Case:
        case = self._store.get(case_id)
        for _ in range(64):  # a bound: no case may spin forever
            if case.is_terminal or waiting_on_a_person(case):
                return case
            case = self._step(case, now, actor)
        raise RuntimeError(f"case {case_id} did not settle in 64 steps")  # pragma: no cover

    def _step(self, case: Case, now: datetime, actor: Actor) -> Case:
        """One automatic transition. Each state has exactly one handler (see `_STEPS`)."""
        handler = self._STEPS.get(case.state)
        if handler is None:
            raise AssertionError(f"no automatic step from {case.state}")  # pragma: no cover
        inputs = self._load(case.recipient_id, case.medicine_id, now)
        plan = plan_case(inputs, self._policy, credit_qty=case.credited_qty)
        return handler(self, case, inputs, plan, actor, now)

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
        events = self._store.events(case.case_id)
        planned = next(e for e in reversed(events) if e.action is Action.SUBMIT_PLAN).payload
        sent = next((e for e in reversed(events) if e.action is Action.CONFIRM_DISPATCH), None)
        got = next(e for e in reversed(events) if e.action is Action.CONFIRM_RECEIPT).payload
        result = reconcile(
            planned["lines"],
            sent.payload.get("lines", planned["lines"]) if sent else planned["lines"],
            got["lines"],
        )
        reason = (
            "plan, dispatch and receipt agree"
            if not result.discrepancies and result.status.value == "matched"
            else f"{result.status.value}: {len(result.discrepancies)} discrepancy record(s)"
        )
        return self.act(
            case.case_id, Action.RECONCILE, actor, now, reason=reason, payload=result.as_payload()
        )

    def _step_reconciled(
        self, case: Case, inputs: CaseInputs, plan: CasePlan, actor: Actor, now: datetime
    ) -> Case:
        if case.received_qty is not None and case.received_qty >= case.plan_qty:
            remaining = max(0, case.need_qty - case.credited_qty - case.received_qty)
            return self.act(
                case.case_id,
                Action.RESOLVE,
                actor,
                now,
                payload={"remaining_need": remaining},
            )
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

    # ------------------------------------------------------------------ execution (D-048)
    def _plan_event(self, case_id: str) -> CaseEvent:
        return next(
            e for e in reversed(self._store.events(case_id)) if e.action is Action.SUBMIT_PLAN
        )

    def _approved_plan_violations(self, case: Case, now: datetime) -> list[str]:
        """Re-verify the approved plan against today's stock with the independent verifier.

        Need drifting with the calendar is not a reason to cancel a plan a person approved, so
        over-allocation is ignored; every rule about the source's stock still applies.
        """
        plan = self._plan_event(case.case_id).payload
        lines = tuple(
            TransferLine(
                ln["source_id"],
                ln["batch_no"],
                int(ln["quantity"]),
                date.fromisoformat(ln["expiry"]),
            )
            for ln in plan["lines"]
        )
        option = ResolutionOption(
            option_id=plan["option_id"],
            kind=OptionKind(plan["kind"]),
            lines=lines,
            source_ids=tuple(plan["source_ids"]),
            total_qty=int(plan["total_qty"]),
            need_qty=int(plan["need_qty"]),
            covers_need=int(plan["total_qty"]) >= int(plan["need_qty"]),
            shortfall=0,
            requires_verification=tuple(plan.get("requires_verification", ())),
            max_distance_km=None,
            est_transit_hours=None,
            min_headroom=0,
            tradeoffs=(),
        )
        inputs = self._load(case.recipient_id, case.medicine_id, now)
        found = verify_option(option, inputs, self._policy)
        return [
            f"{v.code.value}: {v.message}"
            for v in found
            if v.code is not ViolationCode.OVER_ALLOCATION
        ]

    def _invalidate_if_stale(self, case: Case, now: datetime) -> Case | None:
        """If the approved plan no longer verifies, record it and send the case back to planning."""
        problems = self._approved_plan_violations(case, now)
        if not problems:
            return None
        return self.act(
            case.case_id,
            Action.SOURCE_STOCK_INVALID,
            SYSTEM_ACTOR,
            now,
            reason="stock at the source changed since approval: " + "; ".join(problems[:3]),
            payload={"violations": problems},
        )

    def _dispatch_details(self, case: Case, data: dict[str, Any], now: datetime) -> dict[str, Any]:
        """Fill in and check what the source reports: lines, vehicle and ETA (FR-EXE-02)."""
        plan = self._plan_event(case.case_id).payload
        lines = data.get("lines")
        if lines is None:
            lines = [
                {
                    "source_id": ln["source_id"],
                    "batch_no": ln["batch_no"],
                    "quantity": ln["quantity"],
                }
                for ln in plan["lines"]
            ]
        if not isinstance(lines, list) or not lines:
            raise GuardFailed("dispatch lines must be a non-empty list")
        total = 0
        for ln in lines:
            qty = ln.get("quantity") if isinstance(ln, dict) else None
            if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
                raise GuardFailed("dispatch quantities must be positive whole numbers")
            if not isinstance(ln.get("batch_no"), str) or not ln["batch_no"]:
                raise GuardFailed("every dispatch line needs a batch number")
            total += qty
        if data.get("eta") is None:
            data["eta"] = (now + timedelta(hours=self._transit_hours(case))).isoformat()
        else:
            try:
                eta = datetime.fromisoformat(str(data["eta"]))
            except ValueError as exc:
                raise GuardFailed("eta must be an ISO date and time") from exc
            if eta.tzinfo is None:
                raise GuardFailed("eta must carry a time zone")
            if eta < now:
                raise GuardFailed("the ETA is in the past")
        return {**data, "lines": lines, "dispatched_qty": total}

    def _transit_hours(self, case: Case) -> float:
        """Slowest source's door-to-door estimate, or a day when distances are unknown."""
        inputs = self._load(case.recipient_id, case.medicine_id, case.updated_at)
        hours: list[float] = []
        for sid in case.source_ids:
            km = distance_km(inputs.recipient, inputs.facilities[sid])
            hours.append(
                transit_hours(km, self._policy)
                if km is not None
                else 24.0 * self._policy.transit_days
            )
        return max(hours, default=24.0)

    # ------------------------------------------------------------------ the watchdog (D-048)
    def sweep(self, now: datetime) -> SweepReport:
        """Look at every live case once: nudge what is waiting, repair what is stuck, never decide.

        Safe to run as often as you like: reminders are recorded once per level.
        """
        report = SweepReport()
        for case in self._store.list_cases(live_only=True):
            report.checked += 1
            try:
                with self._session.begin_nested():
                    self._sweep_case(case, now, report)
            except Exception as exc:  # one broken case must not blind the watchdog to the rest
                report.errors.append((case.case_id, f"{type(exc).__name__}: {exc}"))
        return report

    def _sweep_case(self, case: Case, now: datetime, report: SweepReport) -> None:
        if not waiting_on_a_person(case):  # an automatic step was interrupted
            before = case.state
            case = self.advance(case.case_id, now)
            report.advanced.append((case.case_id, f"{before.value} -> {case.state.value}"))
        if case.state is CaseState.APPROVED:
            stale = self._invalidate_if_stale(case, now)
            if stale is not None:
                report.invalidated.append(case.case_id)
                case = self.advance(case.case_id, now)
        if case.state is CaseState.ESCALATED:
            inputs = self._load(case.recipient_id, case.medicine_id, now)
            plan = plan_case(inputs, self._policy, credit_qty=case.credited_qty)
            if self._untried(case, plan):
                self.act(
                    case.case_id,
                    Action.NEW_OPTION,
                    SYSTEM_ACTOR,
                    now,
                    reason="new evidence: a verified option now exists",
                )
                report.reopened.append(case.case_id)
                case = self.advance(case.case_id, now)
        events = self._store.events(case.case_id)
        deadline = deadline_for(case, events, self._policy)
        if deadline is None or not deadline.overdue(now):
            return
        level = deadline.level(now, self._policy)
        if level <= reminders_sent(events, entered_at(events).seq):
            return
        late = (now - deadline.due_at).total_seconds() / 3600
        self.annotate(
            case.case_id,
            Annotation(
                SYSTEM_ACTOR,
                {
                    "kind": "overdue",
                    "wait": deadline.kind.value,
                    "level": level,
                    "scope": deadline.scope.value,
                    "role": deadline.role.value if deadline.role else None,
                    "what": deadline.what,
                    "due_at": deadline.due_at.isoformat(),
                    "hours_late": round(late, 1),
                },
                reason=f"{late:.0f} h past the deadline, waiting for {deadline.what}",
            ),
            now,
        )
        report.reminded.append((case.case_id, level))

    def _untried(self, case: Case, plan: CasePlan) -> list[ResolutionOption]:
        """Verified options not yet put before an approver, best first."""
        tried = {
            e.payload["option_id"]
            for e in self._store.events(case.case_id)
            if e.action is Action.SUBMIT_PLAN
        }
        return [o for o in plan.options if o.option_id not in tried and o.total_qty > 0]
