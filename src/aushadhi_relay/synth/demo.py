"""A busy demo district: cases opened from the simulated district-year at different stages.

The district-year simulator (D-059) gives a district with seasonal demand, late supply and
outbreaks. This module opens cases for its worst shortages with the real rules and walks a few of
them forward the way people would, so that someone signing in finds an inbox that already has work
in every stage (waiting for an approver, approved, in transit, resolved, sent back). Everything goes
through `CaseService.act`, so each step passes the same authority and guard checks as in the
console; nothing here can approve for a person who may not.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from aushadhi_relay.cases import (
    Action,
    Actor,
    ActorKind,
    Case,
    CaseState,
    GuardFailed,
    NotAuthorised,
)
from aushadhi_relay.cases.service import CaseService
from aushadhi_relay.db.repository import InventoryRepository
from aushadhi_relay.domain import Role
from aushadhi_relay.policy import Policy
from aushadhi_relay.synth.year import YearRun

# The stage each opened case is taken to, in order of how bad the shortage is. Cases beyond the
# list stay where the rules leave them (waiting for an approver, or escalated).
STAGES = (
    "waiting",
    "waiting",
    "approved",
    "in_transit",
    "resolved",
    "resolved",
    "sent_back",
    "waiting",
)


@dataclass(frozen=True)
class DemoResult:
    now: datetime  # set the app's clock (SIMULATED_NOW) to this
    cases: tuple[Case, ...]


class _Clock:
    def __init__(self, start: datetime) -> None:
        self.t = start

    def tick(self, minutes: int = 7) -> datetime:
        self.t += timedelta(minutes=minutes)
        return self.t


def _candidates(case: Case, source_id: str | None) -> list[Actor]:
    """People who might hold the authority for a step: each role at the places that matter."""
    places = [None, case.recipient_id] + ([source_id] if source_id else [])
    out = []
    for role in Role:
        for place in dict.fromkeys(places):
            out.append(
                Actor(
                    kind=ActorKind.HUMAN,
                    id=f"demo-{role.value}-{place or 'district'}",
                    role=role,
                    facility_id=place,
                )
            )
    return out


def _try(
    svc: CaseService,
    case_id: str,
    action: Action,
    who: list[Actor],
    clock: _Clock,
    *,
    reason: str = "",
    payload: dict[str, object] | None = None,
) -> Case | None:
    """Do `action` as the first of `who` the rules accept; None if nobody may or a guard says no."""
    at = clock.tick()
    for actor in who:
        try:
            return svc.act(case_id, action, actor, at, reason=reason, payload=payload)
        except NotAuthorised:
            continue
        except GuardFailed:
            return None
    return None


def _plan_lines(svc: CaseService, case: Case) -> list[dict[str, object]]:
    planned = next(
        e for e in reversed(svc.store.events(case.case_id)) if e.action is Action.SUBMIT_PLAN
    )
    return [dict(ln) for ln in planned.payload["lines"]]


def _source_of(svc: CaseService, case: Case) -> str | None:
    lines = _plan_lines(svc, case)
    return str(lines[0]["source_id"]) if lines and lines[0].get("source_id") else None


def _walk(svc: CaseService, case: Case, stage: str, clock: _Clock) -> Case:
    if stage == "waiting" or case.state is not CaseState.AWAITING_APPROVAL:
        return svc.store.get(case.case_id)
    cid = case.case_id
    people = _candidates(case, _source_of(svc, case))
    if stage == "sent_back":
        _try(
            svc,
            cid,
            Action.REJECT,
            people,
            clock,
            reason="The source store needs this stock for its own clinics this week.",
        )
        return svc.advance(cid, clock.tick())
    if (
        _try(svc, cid, Action.APPROVE, people, clock, reason="Stock list checked; approved.")
        is None
    ):
        return svc.store.get(cid)
    if stage == "approved":
        return svc.store.get(cid)
    if _try(svc, cid, Action.CONFIRM_DISPATCH, people, clock) is None:
        return svc.store.get(cid)
    _try(svc, cid, Action.MARK_IN_TRANSIT, people, clock)
    if stage == "in_transit":
        return svc.store.get(cid)
    lines = [
        {"batch_no": ln["batch_no"], "quantity": ln["quantity"]}
        for ln in _plan_lines(svc, svc.store.get(cid))
    ]
    total = sum(int(str(ln["quantity"])) for ln in lines)
    _try(
        svc,
        cid,
        Action.CONFIRM_RECEIPT,
        people,
        clock,
        payload={"lines": lines, "received_qty": total},
    )
    return svc.advance(cid, clock.tick())


def seed_demo_cases(
    session: Session, run: YearRun, day: date, policy: Policy, now: datetime, limit: int
) -> DemoResult:
    """Open up to `limit` cases for the district's worst shortages near `day`, then walk them."""
    svc = CaseService(session, policy)
    clock = _Clock(now)
    if session.execute(text("SELECT 1 FROM shortage_case LIMIT 1")).first() is not None:
        return DemoResult(now=now, cases=())  # already has cases: never add to a working district
    seen: set[tuple[str, str]] = set()
    pool = sorted(
        (e for e in run.episodes if e.stockout),
        key=lambda e: (abs((e.start - day).days) > 21, -e.unmet_units),
    )
    cases: list[Case] = []
    left_to_verify = False
    staged = 0
    known = {f.id for f in InventoryRepository(session).list_facilities()}
    for e in pool:
        key = (e.facility_id, e.medicine_id)
        if len(cases) >= limit:
            break
        if key in seen or e.facility_id not in known:
            continue
        seen.add(key)
        case = svc.detect(e.facility_id, e.medicine_id, now)
        if case is None:
            continue
        case = svc.advance(case.case_id, clock.tick(2))
        if case.state is CaseState.NEEDS_VERIFICATION:
            if not left_to_verify:  # one case is left waiting for the facility to confirm it
                left_to_verify = True
                cases.append(case)
                continue
            people = _candidates(case, None)
            if _try(svc, case.case_id, Action.FACILITY_CONFIRMS, people, clock) is not None:
                case = svc.advance(case.case_id, clock.tick())
        if case.state is CaseState.AWAITING_APPROVAL:
            stage = STAGES[staged] if staged < len(STAGES) else "waiting"
            staged += 1
            case = _walk(svc, case, stage, clock)
        cases.append(case)
    return DemoResult(now=clock.tick(5), cases=tuple(cases))
