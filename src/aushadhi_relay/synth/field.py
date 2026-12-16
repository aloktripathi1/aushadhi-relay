"""A simulated field: seeded people who answer, stall, refuse and make mistakes (D-048).

The simulator plays the facilities against the *real* `CaseService` on a real database, with an
injected clock. Every few simulated hours the watchdog sweeps. After every step it checks the
invariants that make a case unable to stall silently. It is a test instrument, not a model of
how people behave: the faults are the ones that can occur, in random order and timing.

    simulate(session, scenario_id, seed) -> RunResult

Two runs with the same seed are identical.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from aushadhi_relay.cases import (
    HUMAN_ONLY_ACTIONS,
    TERMINAL_STATES,
    Action,
    Actor,
    ActorKind,
    Case,
    CaseState,
    replay,
)
from aushadhi_relay.cases.deadlines import deadline_for, entered_at, reminders_sent
from aushadhi_relay.cases.service import CaseService, waiting_on_a_person
from aushadhi_relay.chat.dispatcher import chat_observer
from aushadhi_relay.chat.model import MessageStatus
from aushadhi_relay.db.chat_store import ChatStore
from aushadhi_relay.db.repository import InventoryRepository
from aushadhi_relay.domain import FacilityType, Provenance, ProvenanceKind, Role, StockStatus
from aushadhi_relay.policy import Policy, load_policy
from aushadhi_relay.synth.scenarios import build_scenario
from aushadhi_relay.synth.seed import seed_world

SWEEP_EVERY = timedelta(hours=6)
MAX_ACTIONS = 90  # a run that has not settled by then is itself a failure
CALM_AFTER = 40  # from here on the people behave, so a run can always finish

_ROLE_AT = {
    FacilityType.WAREHOUSE: Role.STORE_MANAGER,
    FacilityType.CHC: Role.CHC_MEDICAL_OFFICER,
    FacilityType.DISTRICT_HOSPITAL: Role.CHC_MEDICAL_OFFICER,
    FacilityType.PHC: Role.FACILITY_INCHARGE,
}
_NEEDS_A_PERSON = {
    CaseState.NEEDS_VERIFICATION,
    CaseState.AWAITING_APPROVAL,
    CaseState.APPROVED,
    CaseState.DISPATCHED,
    CaseState.IN_TRANSIT,
    CaseState.ESCALATED,
    CaseState.RECONCILED,  # only when held for an unmatched receipt (D-055)
}


@dataclass
class RunResult:
    scenario: str
    seed: int
    case: Case
    log: list[str] = field(default_factory=list)
    sweeps: int = 0
    reminders: int = 0
    faults: set[str] = field(default_factory=set)

    @property
    def settled(self) -> bool:
        return self.case.is_terminal


class InvariantBroken(AssertionError):
    pass


def human(role: Role, facility_id: str | None) -> Actor:
    return Actor(
        kind=ActorKind.HUMAN, id=f"sim-{role.value}-{facility_id or 'district'}",
        role=role, facility_id=facility_id,
    )  # fmt: skip


Move = tuple[float, Callable[[], None]]  # hours until someone acts, and what they do


class Field:
    """One simulated run."""

    def __init__(self, session: Session, scenario_id: str, seed: int, policy: Policy | None = None):
        self.session = session
        self.policy = policy or load_policy()
        self.rng = random.Random(f"field:{scenario_id}:{seed}")
        sc = build_scenario(scenario_id)
        seed_world(session, sc.world)
        session.flush()
        self.truth = sc.truth
        self.t: datetime = sc.world.now
        self.svc = CaseService(session, self.policy, observers=[chat_observer(session)])
        self.result: RunResult | None = None
        self.scenario_id, self.seed = scenario_id, seed
        self.actions = 0
        self.last_sweep: datetime | None = None
        self._silent_until: datetime | None = None

    # ------------------------------------------------------------------ the loop
    def run(self) -> RunResult:
        case = self.svc.detect(self.truth.recipient_id, self.truth.medicine_id, self.t)
        assert case is not None, "the scenario must contain a shortage"
        cid = case.case_id
        self.result = RunResult(self.scenario_id, self.seed, case)
        self.svc.advance(cid, self.t)
        self.check(cid)
        while not (case := self.svc.store.get(cid)).is_terminal:
            if self.actions >= MAX_ACTIONS:
                raise InvariantBroken(
                    f"{self.scenario_id}/{self.seed}: no settlement in {MAX_ACTIONS} actions"
                )
            delay, act = self.next_move(case)
            self.wait(cid, delay, case.state)
            case = self.svc.store.get(cid)
            if case.state is not self.state_before_wait:  # the world moved on while we waited
                continue
            act()
            self.actions += 1
            self.check(cid)
        self.result.case = self.svc.store.get(cid)
        self.check(cid)
        return self.result

    def wait(self, cid: str, hours: float, state: CaseState) -> None:
        """Let time pass, sweeping as the watchdog would. Stops early if the case moved."""
        self.state_before_wait = state
        end = self.t + timedelta(hours=hours)
        while self.t < end:
            self.t = min(end, self.t + SWEEP_EVERY)
            self.sweep(cid)
            if self.svc.store.get(cid).state is not state:
                return

    def sweep(self, cid: str) -> None:
        assert self.result is not None
        report = self.svc.sweep(self.t)
        self.result.sweeps += 1
        self.result.reminders += len(report.reminded)
        if report.errors:
            raise InvariantBroken(f"sweep errors: {report.errors}")
        self.check(cid, swept=True)

    def note(self, text: str) -> None:
        assert self.result is not None
        self.result.log.append(f"{self.t:%d %H:%M} {text}")

    def fault(self, name: str) -> None:
        assert self.result is not None
        self.result.faults.add(name)

    # ------------------------------------------------------------------ what people do
    def calm(self) -> bool:
        return self.actions >= CALM_AFTER

    def chance(self, p: float) -> bool:
        return not self.calm() and self.rng.random() < p

    def slow(self, usual: float) -> float:
        """Hours until someone acts: usually quick, sometimes very late, never past a few days."""
        if self.chance(0.25):
            self.fault("slow_response")
            return self.rng.uniform(2, 6) * 24 * (0.25 if usual < 12 else 1)
        return self.rng.uniform(0.1, usual)

    def next_move(self, case: Case) -> Move:
        sl = self.policy.service_levels
        cid, s = case.case_id, case.state
        if s is CaseState.NEEDS_VERIFICATION:
            refute = self.chance(0.3)
            who = human(Role.FACILITY_INCHARGE, case.recipient_id)
            action = Action.FACILITY_REFUTES if refute else Action.FACILITY_CONFIRMS
            if refute:
                self.fault("facility_refutes")
            return self.slow(sl.verification_hours), lambda: self.do(
                cid, action, who, reason="counted the shelf"
            )
        if s is CaseState.AWAITING_APPROVAL:
            return self.slow(sl.approval_hours[case.urgency] if case.urgency else 24), (
                lambda: self.approve_or_not(case)
            )
        if s is CaseState.APPROVED:
            return self.slow(sl.dispatch_hours[case.urgency] if case.urgency else 24), (
                lambda: self.dispatch(case)
            )
        if s is CaseState.DISPATCHED:
            return self.slow(sl.departure_hours), lambda: self.depart(case)
        if s is CaseState.IN_TRANSIT:
            return self.travel(case)
        if s is CaseState.ESCALATED:
            return self.officer_on_escalation(case)
        if case.held_for_discrepancy:
            return self.officer_on_discrepancy(case)
        raise InvariantBroken(f"{s.value}: the system should have moved this case")

    def source_actor(self, case: Case) -> Actor:
        inputs = self.svc._load(case.recipient_id, case.medicine_id, self.t)
        source = self.rng.choice(case.source_ids)
        return human(_ROLE_AT[inputs.facilities[source].type], source)

    def approver_actor(self, case: Case) -> Actor:
        role = case.required_approver or Role.DISTRICT_OFFICER
        if role is Role.DISTRICT_OFFICER:
            return human(role, None)
        inputs = self.svc._load(case.recipient_id, case.medicine_id, self.t)
        host = next(
            (s for s in case.source_ids if _ROLE_AT[inputs.facilities[s].type] is role), None
        )
        return human(role, host or ("wh-01" if role is Role.STORE_MANAGER else "chc-01"))

    def do(self, cid: str, action: Action, who: Actor, **kw: Any) -> None:
        self.note(f"{who.id}: {action.value}")
        self.svc.act(cid, action, who, self.t, **kw)
        self.svc.advance(cid, self.t)

    def approve_or_not(self, case: Case) -> None:
        who, cid = self.approver_actor(case), case.case_id
        roll = self.rng.random() if not self.calm() else 0.0
        if roll < 0.12:
            self.fault("rejected")
            self.do(cid, Action.REJECT, who, reason="stock needed at the source")
        elif roll < 0.18:
            self.fault("asked_for_info")
            self.do(cid, Action.REQUEST_INFO, who, reason="is a vehicle free?")
        elif roll < 0.24:
            self.fault("modified")
            self.do(cid, Action.MODIFY, who, reason="send less")
        else:
            self.do(cid, Action.APPROVE, who, reason="reviewed")

    def dispatch(self, case: Case) -> None:
        who, cid = self.source_actor(case), case.case_id
        if self.chance(0.12):
            self.fault("no_transport")
            return self.do(cid, Action.TRANSPORT_UNAVAILABLE, who, reason="no vehicle today")
        changed = self.chance(0.15)
        if changed:
            self.fault("stock_changed_after_approval")
            self.change_stock(case.source_ids[0], case.medicine_id)
        self.do(
            cid, Action.CONFIRM_DISPATCH, who, payload={"vehicle": f"UP-{self.rng.randint(10, 99)}"}
        )
        if changed and self.svc.store.get(cid).state is CaseState.DISPATCHED:
            raise InvariantBroken(
                "stock was dispatched from a source that had reported it unusable"
            )

    def depart(self, case: Case) -> None:
        who, cid = self.source_actor(case), case.case_id
        if self.chance(0.1):
            self.fault("no_transport_after_handover")
            return self.do(cid, Action.TRANSPORT_UNAVAILABLE, who, reason="vehicle broke down")
        self.do(cid, Action.MARK_IN_TRANSIT, who)

    def travel(self, case: Case) -> Move:
        cid = case.case_id
        recipient = human(Role.FACILITY_INCHARGE, case.recipient_id)
        roll = self.rng.random() if not self.calm() else 0.0
        eta_gap = max(0.0, ((case.eta or self.t) - self.t).total_seconds() / 3600)
        plan = case.plan_qty
        if roll < 0.12:  # never arrives; the recipient says so only after the grace period
            self.fault("lost_in_transit")
            wait = (
                eta_gap + self.policy.service_levels.receipt_grace_hours + self.rng.uniform(1, 30)
            )
            return wait, lambda: self.do(
                cid, Action.TRANSIT_FAILED, recipient, reason="nothing arrived"
            )
        if roll < 0.30:
            self.fault("short_receipt")
            qty = max(1, int(plan * self.rng.uniform(0.1, 0.9)))
            lines = [{"batch_no": "SIM", "quantity": qty}]
        elif roll < 0.36:
            self.fault("over_receipt")
            lines = [{"batch_no": "SIM", "quantity": plan + self.rng.randint(1, 50)}]
        elif roll < 0.44:
            self.fault("wrong_batch")
            lines = [{"batch_no": "NOT-ON-THE-PLAN", "quantity": plan}]
        else:
            lines = [
                {"batch_no": ln["batch_no"], "quantity": ln["quantity"]}
                for ln in self.plan_lines(cid)
            ]
        late = self.chance(0.2)
        if late:
            self.fault("late_delivery")
        wait = eta_gap + (self.rng.uniform(12, 60) if late else self.rng.uniform(0, 4))

        def receive() -> None:
            self.note(f"recipient confirms {sum(int(str(ln['quantity'])) for ln in lines)}")
            self.svc.confirm_receipt(cid, recipient, lines, self.t)

        return wait, receive

    def plan_lines(self, cid: str) -> list[dict[str, object]]:
        event = self.svc._plan_event(cid)
        return list(event.payload["lines"])

    def officer_on_escalation(self, case: Case) -> Move:
        cid, officer = case.case_id, human(Role.DISTRICT_OFFICER, None)
        if self.chance(0.25):
            self.fault("restocked_while_escalated")
            return self.slow(24), lambda: self.restock_and_wait(case)
        return self.slow(self.policy.service_levels.escalation_review_hours), lambda: self.do(
            cid, Action.AUTHORISE_CLOSURE, officer, reason="will re-indent"
        )

    def officer_on_discrepancy(self, case: Case) -> Move:
        cid, officer = case.case_id, human(Role.DISTRICT_OFFICER, None)
        wait = self.slow(self.policy.service_levels.escalation_review_hours)
        if self.chance(0.5):
            self.fault("discrepancy_rejected")
            return wait, lambda: self.do(
                cid, Action.REJECT_RECEIPT, officer, reason="not the batch we planned"
            )
        self.fault("discrepancy_accepted")
        return wait, lambda: self.do(
            cid, Action.ACCEPT_DISCREPANCY, officer, reason="checked with the store"
        )

    def restock_and_wait(self, case: Case) -> None:
        self.change_stock("wh-01", case.medicine_id, quantity=20000, status=StockStatus.AVAILABLE)
        self.svc.sweep(self.t + SWEEP_EVERY)  # the next sweep notices; time moves with it
        self.t += SWEEP_EVERY

    def change_stock(
        self,
        facility: str,
        medicine: str,
        *,
        quantity: int | None = None,
        status: StockStatus | None = None,
    ) -> None:
        """A facility files a new stock report (a fresh reading of each batch it holds)."""
        repo = InventoryRepository(self.session)
        fresh = Provenance(
            source="field-sim", kind=ProvenanceKind.REPORTED, as_of=self.t, confidence=0.9
        )
        for b in repo.current_stock(facility, medicine):
            update: dict[str, object] = {"provenance": fresh}
            update["status"] = status or StockStatus.QUARANTINED
            if quantity is not None:
                update["quantity"] = quantity
            repo.add_stock([b.model_copy(update=update)])
        self.session.flush()
        self.note(f"{facility} files a new stock report")

    # ------------------------------------------------------------------ invariants
    def check(self, cid: str, *, swept: bool = False) -> None:
        store = self.svc.store
        case, events = store.get(cid), store.events(cid)
        where = f"{self.scenario_id}/seed {self.seed}/{case.state.value}"

        def broken(why: str) -> InvariantBroken:
            tail = "\n  ".join((self.result.log if self.result else [])[-8:])
            return InvariantBroken(f"{where}: {why}\n  {tail}")

        if replay(events) != case:
            raise broken("the stored case differs from a replay of its events")
        if [e.seq for e in events] != list(range(1, len(events) + 1)):
            raise broken("event numbers have a gap")
        for e in events:
            if e.action in HUMAN_ONLY_ACTIONS and e.actor.kind is not ActorKind.HUMAN:
                raise broken(f"{e.action.value} was recorded by a {e.actor.kind.value}")
            if e.action is Action.SUBMIT_PLAN and e.payload.get("verifier_violations") != []:
                raise broken("a plan reached approval without a clean verification")
        approvals = [e for e in events if e.action is Action.APPROVE]
        if case.approved_by is not None and not approvals:
            raise broken("a case says it was approved but no approval exists")
        if case.state is CaseState.RESOLVED and (case.received_qty or 0) < case.plan_qty:
            raise broken("resolved without receiving the approved quantity")
        if case.state is CaseState.RESOLVED and case.reconcile_status != "matched":
            accepted = [e for e in events if e.action is Action.ACCEPT_DISCREPANCY]
            if not accepted or accepted[-1].actor.kind is not ActorKind.HUMAN:
                raise broken("resolved over an unmatched receipt that no person accepted")
        if case.state in TERMINAL_STATES:
            return
        if not waiting_on_a_person(case):
            raise broken("an automatic state was left unattended")
        # Every wait has a named owner and a deadline, and an overdue one has been said out loud.
        deadline = deadline_for(case, events, self.policy)
        if deadline is None:
            raise broken("a case waits on a person with no deadline")
        if swept and deadline.overdue(self.t):
            need = deadline.level(self.t, self.policy)
            sent = reminders_sent(events, entered_at(events).seq)
            if sent < need:
                raise broken(f"overdue at level {need} but only {sent} reminder(s) recorded")
        # ...and the person who owes the next step has an open question in Field Chat.
        if case.state in _NEEDS_A_PERSON and (
            case.state is not CaseState.RECONCILED or case.held_for_discrepancy
        ):
            asked = [
                m
                for m in ChatStore(self.session).for_user(Role.DISTRICT_OFFICER, None)
                if m.case_id == cid
                and m.status is MessageStatus.OPEN
                and m.state_at_send is case.state
            ]
            if not asked:
                raise broken("nobody has been asked to take the next step")


def simulate(
    session: Session, scenario_id: str, seed: int, policy: Policy | None = None
) -> RunResult:
    return Field(session, scenario_id, seed, policy).run()
