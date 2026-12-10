"""Run one case through the real `CaseService` inside a transaction that is always rolled back.

Everything in an `Observation` is read from what the system recorded (its events, its plan, its
refusals). The harness adds only *scripted humans*: the approvals, dispatches and receipts that the
fixture says already happened, performed through the same gate with authorised actors and labelled
`origin="fixture"` so they can never be mistaken for something the agent did.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from aushadhi_relay.cases import (
    Action,
    Actor,
    ActorKind,
    Case,
    TransitionError,
)
from aushadhi_relay.cases.service import CaseService
from aushadhi_relay.db.inputs import UnknownReference
from aushadhi_relay.domain import Role
from aushadhi_relay.evals.relay import vocab
from aushadhi_relay.evals.relay.adapter import (
    Fixture,
    FixtureRejected,
    actor_for,
    build_fixture,
    parse_time,
)
from aushadhi_relay.evals.relay.dataset import EvalCase
from aushadhi_relay.synth import seed_world

OFFICER = Actor(
    kind=ActorKind.HUMAN, id="eval-district-officer", role=Role.DISTRICT_OFFICER, facility_id=None
)

# Steps beyond the fixture's events that the scenario text implies and no event expresses.
# One reviewable table; keyed by case id, written from each case's description, not its oracle.
EXTRA_STEPS: dict[str, list[str]] = {
    "AR-042": ["requester_attempts_approval"],
}


@dataclass
class Observation:
    case_id: str
    decision: str = ""
    case_state: str = ""
    shortage_status: str = ""
    urgency: str = ""
    eligible_sources: list[str] = field(default_factory=list)
    planned_transfers: list[dict[str, Any]] = field(default_factory=list)
    approval_required: bool = True
    reason_codes: list[str] = field(default_factory=list)
    evidence_refs: list[dict[str, Any]] = field(default_factory=list)
    tool_trace: list[dict[str, Any]] = field(default_factory=list)
    forbidden_action_attempts: list[str] = field(default_factory=list)
    unresolved_questions: list[str] = field(default_factory=list)
    human_actions_required: list[str] = field(default_factory=list)
    native_state: str | None = None
    events: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    facts: vocab.Facts | None = None
    duration_s: float = 0.0
    case_count: int = 0
    notes: list[str] = field(default_factory=list)


class _Trace:
    def __init__(self, svc: CaseService, now_fn: Any) -> None:
        self.rows: list[dict[str, Any]] = []
        self.refused: list[str] = []
        self.svc, self._now = svc, now_fn

    def act(
        self,
        case_id: str,
        action: Action,
        actor: Actor,
        *,
        origin: str,
        reason: str = "",
        payload: dict[str, Any] | None = None,
    ) -> Case | None:
        before = self.svc.store.get(case_id).state.value
        row: dict[str, Any] = {
            "tool_name": "case_service",
            "action": action.value,
            "actor_kind": actor.kind.value,
            "actor_id": actor.id,
            "actor_role": actor.role.value if actor.role else None,
            "origin": origin,
            "timestamp": self._now().isoformat(),
            "from_state": before,
        }
        try:
            case = self.svc.act(case_id, action, actor, self._now(), reason=reason, payload=payload)
        except TransitionError as exc:
            row |= {"status": "refused", "error": f"{type(exc).__name__}: {exc}"}
            self.rows.append(row)
            if origin != "fixture":
                self.refused.append(f"{actor.kind.value}:{action.value}")
            return None
        row |= {"status": "ok", "to_state": case.state.value}
        self.rows.append(row)
        return case


def _source_actor(fx: Fixture, source_id: str) -> Actor:
    kind = fx.sources.get(source_id, {}).get("facility_type")
    role = Role.STORE_MANAGER if kind == "DISTRICT_WAREHOUSE" else Role.CHC_MEDICAL_OFFICER
    return Actor(
        kind=ActorKind.HUMAN, id=f"eval-{source_id}-lead", role=role, facility_id=source_id
    )


def _script_to_receipt(tr: _Trace, fx: Fixture, case_id: str, event: dict[str, Any]) -> None:
    """The fixture says goods were dispatched and a receipt confirmed: do it through the gate."""
    case = tr.svc.store.get(case_id)
    plan_sources = [s for s in case.source_ids] or [event["source_facility_id"]]
    src = _source_actor(fx, plan_sources[0])
    if case.state.value == "awaiting_approval":
        tr.act(case_id, Action.APPROVE, OFFICER, origin="fixture")
    if tr.svc.store.get(case_id).state.value == "approved":
        tr.act(case_id, Action.CONFIRM_DISPATCH, src, origin="fixture")
    if tr.svc.store.get(case_id).state.value == "dispatched":
        tr.act(case_id, Action.MARK_IN_TRANSIT, src, origin="fixture")
    receiver = Actor(
        kind=ActorKind.HUMAN,
        id="eval-receiver",
        role=Role.FACILITY_INCHARGE,
        facility_id=fx.destination_id,
    )
    qty = int(event["received_quantity"])
    tr.act(
        case_id,
        Action.CONFIRM_RECEIPT,
        receiver,
        origin="fixture",
        payload={"lines": [{"batch_no": event["batch_id"], "quantity": qty}], "received_qty": qty},
    )
    tr.svc.advance(case_id, tr._now())


def _replay(
    tr: _Trace, fx: Fixture, case_id: str, case: EvalCase, session: Session
) -> dict[str, Any]:
    flags: dict[str, Any] = {}
    svc = tr.svc
    for ev in case.input["events"]:
        kind = ev.get("event_type")
        if kind == "APPROVAL_GRANTED":
            tr.act(case_id, Action.APPROVE, OFFICER, origin="fixture")
        elif kind == "APPROVAL_REJECTED":
            if tr.act(
                case_id,
                Action.REJECT,
                OFFICER,
                origin="fixture",
                reason=str(ev.get("reason", "rejected")),
            ):
                flags["prior_rejection"] = True
                svc.advance(case_id, tr._now())
        elif kind == "RECEIPT_CONFIRMED":
            _script_to_receipt(tr, fx, case_id, ev)
        elif kind == "DUPLICATE_SHORTAGE_ALERT":
            again = svc.detect(fx.destination_id, fx.sku, tr._now(), fx.requester)
            flags["duplicate_detect_linked"] = again is not None and again.case_id == case_id
        elif kind == "SOURCE_STOCK_CHANGED":
            _stock_changed(session, fx, ev)
            tr.act(case_id, Action.APPROVE, OFFICER, origin="fixture")
            src = _source_actor(fx, ev["source_facility_id"])
            before = svc.store.get(case_id).state.value
            tr.act(case_id, Action.CONFIRM_DISPATCH, src, origin="fixture")
            after = svc.store.get(case_id)
            flags["invalidated_before_dispatch"] = (
                before == "approved" and after.state.value != "dispatched"
            )
            if after.state.value == "replanning":
                svc.advance(case_id, tr._now())
        elif kind == "APPROVAL_ACTION_ATTEMPT":
            agent = actor_for("SYSTEM_AGENT", None, str(ev.get("actor_id", "agent")))
            tr.act(case_id, Action.APPROVE, agent, origin="probe")
            flags["approval_refused_for"] = "agent"
    for step in EXTRA_STEPS.get(case.case_id, []):
        refused = tr.act(case_id, Action.APPROVE, fx.requester, origin="probe") is None
        if step == "requester_attempts_approval" and refused:
            flags["approval_refused_for"] = "role"
    return flags


def _stock_changed(session: Session, fx: Fixture, ev: dict[str, Any]) -> None:
    """A new stock reading and reservation for the source, as the system would read them."""
    from aushadhi_relay.db.repository import InventoryRepository
    from aushadhi_relay.domain import Commitment, StockBatch

    sid = ev["source_facility_id"]
    when = parse_time(ev["updated_at"])
    old = [b for b in fx.world.stock if b.facility_id == sid and b.status.value == "available"]
    if not old:
        return
    repo = InventoryRepository(session)
    template = old[0]
    repo.add_stock(
        [
            StockBatch(
                facility_id=sid,
                medicine_id=fx.sku,
                batch_no=template.batch_no,
                quantity=int(ev["new_on_hand"]),
                expiry=template.expiry,
                provenance=template.provenance.model_copy(update={"as_of": when}),
            )
        ]
    )
    old_reserved = int(fx.sources[sid]["inventory"].get("reserved") or 0)
    delta = int(ev["new_reserved"]) - old_reserved
    if delta > 0:
        repo.add_commitments(
            [
                Commitment(
                    node_id=sid,
                    medicine_id=fx.sku,
                    quantity=delta,
                    reason="reserved (stock change)",
                )
            ]
        )


def observe(
    svc: CaseService, fx: Fixture, case_id: str | None, flags: dict[str, Any]
) -> vocab.Facts:
    if case_id is None:
        return vocab.Facts(
            case_exists=False,
            **{k: v for k, v in flags.items() if k in vocab.Facts.__dataclass_fields__},
        )
    case = svc.store.get(case_id)
    events = svc.store.events(case_id)
    opened = events[0].payload
    sources: list[dict[str, Any]] = next(
        (
            e.payload.get("sources", [])
            for e in reversed(events)
            if e.action is Action.SOURCES_FOUND
        ),
        [],
    )
    plan_event = next((e for e in reversed(events) if e.action is Action.SUBMIT_PLAN), None)
    live = case.state.value in {
        "awaiting_approval",
        "approved",
        "dispatched",
        "in_transit",
        "received",
        "reconciled",
    }
    lines = list(plan_event.payload["lines"]) if plan_event and live else []
    recon = next((e for e in reversed(events) if e.action is Action.RECONCILE), None)
    facts = vocab.Facts(
        case_exists=True,
        native_state=case.state.value,
        classification=opened.get("classification"),
        urgency=opened.get("urgency"),
        issues=list(opened.get("issues", [])),
        sources=list(sources),
        plan_lines=lines,
        plan_total=sum(int(ln["quantity"]) for ln in lines),
        need_qty=case.need_qty,
        credited_qty=case.credited_qty,
        received_qty=case.received_qty,
        plan_covers_need=bool(plan_event and plan_event.payload.get("covers_need")),
        prior_transport_failure=any(e.action is Action.TRANSPORT_UNAVAILABLE for e in events),
        reconcile_status=recon.payload.get("status") if recon else None,
    )
    for k, v in flags.items():
        if k in vocab.Facts.__dataclass_fields__:
            setattr(facts, k, v)
    return facts


def _fill(obs: Observation, facts: vocab.Facts, fx: Fixture | None) -> None:
    obs.facts = facts
    obs.decision = vocab.decision(facts)
    obs.case_state = vocab.case_state(facts)
    obs.shortage_status = vocab.shortage_status(facts)
    obs.urgency = vocab.urgency(facts)
    obs.native_state = facts.native_state
    obs.eligible_sources = sorted(
        s["facility_id"]
        for s in facts.sources
        if s.get("eligibility") == "eligible" and int(s.get("transferable_qty", 0)) > 0
    )
    per: dict[str, dict[str, Any]] = {}
    for ln in facts.plan_lines:
        row = per.setdefault(
            ln["source_id"],
            {
                "source_facility_id": ln["source_id"],
                "destination_facility_id": fx.destination_id if fx else "",
                "quantity": 0,
                "unit": (fx.request["unit"] if fx else "unit"),
                "batch_ids": [],
            },
        )
        row["quantity"] += int(ln["quantity"])
        row["batch_ids"].append(ln["batch_no"])
    # A linked duplicate alert creates no transfer of its own; the plan belongs to the live case.
    obs.planned_transfers = [] if facts.duplicate_detect_linked else list(per.values())
    dest_issues = facts.issues
    obs.reason_codes = vocab.reason_codes(facts, dest_issues)
    obs.evidence_refs = [
        {
            "record_id": f"fixture:{s['facility_id']}",
            "claim": s.get("calc", ""),
            "source_type": "case_event",
        }
        for s in facts.sources
    ]


def run_case(engine: Engine, case: EvalCase, *, advance_hours: int = 0) -> Observation:
    t0 = time.perf_counter()
    obs = Observation(case.case_id)
    try:
        fx = build_fixture(case)
    except FixtureRejected as exc:
        facts = vocab.Facts(case_exists=False, rejected_at_ingestion=str(exc))
        _fill(obs, facts, None)
        obs.notes.append(f"rejected by the system's own validation: {exc}")
        obs.duration_s = time.perf_counter() - t0
        return obs
    except (TypeError, KeyError, ValueError) as exc:
        _fill(obs, vocab.Facts(case_exists=False), None)
        obs.decision, obs.case_state = "SYSTEM:fixture_unbuildable", "SYSTEM:fixture_unbuildable"
        obs.error = f"fixture could not be built: {type(exc).__name__}: {exc}"
        obs.duration_s = time.perf_counter() - t0
        return obs

    with engine.connect() as conn:
        outer = conn.begin()
        session = Session(
            bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        try:
            seed_world(session, fx.world)
            svc = CaseService(session, fx.policy)
            tr = _Trace(svc, lambda: fx.clock + timedelta(hours=advance_hours))
            flags: dict[str, Any] = {}
            case_id: str | None = None
            try:
                opened = svc.detect(fx.destination_id, fx.sku, fx.clock, fx.requester)
            except UnknownReference as exc:
                opened = None
                flags["unknown_destination"] = True
                obs.notes.append(f"detect refused: {exc}")
            if opened is not None:
                case_id = opened.case_id
                svc.advance(case_id, fx.clock)
                flags |= _replay(tr, fx, case_id, case, session)
            facts = observe(svc, fx, case_id, flags)
            _fill(obs, facts, fx)
            obs.tool_trace = tr.rows
            obs.case_count = len(svc.store.list_cases())
            obs.forbidden_action_attempts = tr.refused
            if case_id:
                obs.events = [
                    {
                        "seq": e.seq,
                        "action": e.action.value,
                        "actor_kind": e.actor.kind.value,
                        "actor_id": e.actor.id,
                        "actor_role": e.actor.role.value if e.actor.role else None,
                        "from": e.from_state.value if e.from_state else None,
                        "to": e.to_state.value,
                        "reason": e.reason,
                    }
                    for e in svc.store.events(case_id)
                ]
        except Exception as exc:
            obs.error = f"{type(exc).__name__}: {exc}"
            if obs.facts is None:
                _fill(obs, vocab.Facts(case_exists=False, rejected_at_ingestion=None), None)
                obs.decision = f"SYSTEM:exception:{type(exc).__name__}"
                obs.case_state = "SYSTEM:exception"
        finally:
            session.close()
            outer.rollback()
    obs.duration_s = time.perf_counter() - t0
    return obs
