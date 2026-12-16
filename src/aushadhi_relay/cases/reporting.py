"""A basic district report: where shortages keep coming back and how well they are handled.

Pure: it takes cases with their events and a clock reading, and returns plain data. Every number
is a count or a median of recorded events; nothing is estimated.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from statistics import median
from typing import Any

from aushadhi_relay.cases.deadlines import deadline_for
from aushadhi_relay.cases.model import Action, Case, CaseEvent, CaseState
from aushadhi_relay.policy import Policy


@dataclass(frozen=True)
class RecurringPair:
    recipient_id: str
    medicine_id: str
    cases: int
    live: int
    first_opened: datetime
    last_opened: datetime
    causes: dict[str, int]
    rejections: int
    short_receipts: int
    units_received: int


@dataclass
class DistrictReport:
    since: datetime
    until: datetime
    total: int = 0
    live: int = 0
    resolved: int = 0
    closed_unresolved: int = 0
    not_a_shortage: int = 0
    overdue_now: int = 0
    rejections: int = 0
    short_receipts: int = 0
    transport_problems: int = 0  # transport unavailable, lost or stale-stock replans
    reminders: int = 0
    median_hours_to_approval: float | None = None
    median_hours_to_resolution: float | None = None
    causes: dict[str, int] = field(default_factory=dict)
    by_medicine: dict[str, int] = field(default_factory=dict)
    by_facility: dict[str, int] = field(default_factory=dict)
    recurring: list[RecurringPair] = field(default_factory=list)


def _hours(a: datetime, b: datetime) -> float:
    return round((b - a).total_seconds() / 3600, 1)


def build_report(
    items: Sequence[tuple[Case, Sequence[CaseEvent]]], now: datetime, policy: Policy, days: int = 90
) -> DistrictReport:
    since = now - timedelta(days=days)
    report = DistrictReport(since=since, until=now)
    to_approval: list[float] = []
    to_resolution: list[float] = []
    pairs: dict[tuple[str, str], list[tuple[Case, Sequence[CaseEvent]]]] = defaultdict(list)
    causes: Counter[str] = Counter()
    by_med: Counter[str] = Counter()
    by_fac: Counter[str] = Counter()

    for case, events in items:
        if case.opened_at < since:
            continue
        report.total += 1
        pairs[(case.recipient_id, case.medicine_id)].append((case, events))
        by_med[case.medicine_id] += 1
        by_fac[case.recipient_id] += 1
        if case.state is CaseState.RESOLVED:
            report.resolved += 1
        elif case.state is CaseState.CLOSED_UNRESOLVED:
            report.closed_unresolved += 1
        elif case.state is CaseState.CLOSED_NOT_A_SHORTAGE:
            report.not_a_shortage += 1
        else:
            report.live += 1
            dl = deadline_for(case, events, policy)
            if dl is not None and dl.overdue(now):
                report.overdue_now += 1
        actions = Counter(e.action for e in events)
        report.rejections += actions[Action.REJECT]
        report.short_receipts += actions[Action.RECEIPT_SHORT]
        report.transport_problems += (
            actions[Action.TRANSPORT_UNAVAILABLE]
            + actions[Action.TRANSIT_FAILED]
            + actions[Action.SOURCE_STOCK_INVALID]
        )
        report.reminders += sum(
            1 for e in events if e.action is Action.ANNOTATE and e.payload.get("kind") == "overdue"
        )
        cause = next(
            (e.payload.get("root_cause") for e in events if e.action is Action.RECORD_FINDINGS),
            None,
        )
        if cause:
            causes[str(cause)] += 1
        submitted = next((e for e in events if e.action is Action.SUBMIT_PLAN), None)
        approved = next((e for e in events if e.action is Action.APPROVE), None)
        if submitted and approved:
            to_approval.append(_hours(submitted.at, approved.at))
        done = next(
            (e for e in events if e.action in (Action.RESOLVE, Action.ACCEPT_DISCREPANCY)), None
        )
        if done:
            to_resolution.append(_hours(case.opened_at, done.at))

    report.median_hours_to_approval = median(to_approval) if to_approval else None
    report.median_hours_to_resolution = median(to_resolution) if to_resolution else None
    report.causes = dict(causes.most_common())
    report.by_medicine = dict(by_med.most_common())
    report.by_facility = dict(by_fac.most_common())

    for (recipient, medicine), group in pairs.items():
        if len(group) < 2:
            continue
        pair_causes: Counter[str] = Counter()
        received = 0
        for _, events in group:
            for e in events:
                if e.action is Action.RECORD_FINDINGS and e.payload.get("root_cause"):
                    pair_causes[str(e.payload["root_cause"])] += 1
                if e.action is Action.CONFIRM_RECEIPT:
                    received += int(e.payload.get("received_qty", 0))
        opened = sorted(c.opened_at for c, _ in group)
        report.recurring.append(
            RecurringPair(
                recipient_id=recipient,
                medicine_id=medicine,
                cases=len(group),
                live=sum(not c.is_terminal for c, _ in group),
                first_opened=opened[0],
                last_opened=opened[-1],
                causes=dict(pair_causes.most_common()),
                rejections=sum(1 for _, ev in group for e in ev if e.action is Action.REJECT),
                short_receipts=sum(
                    1 for _, ev in group for e in ev if e.action is Action.RECEIPT_SHORT
                ),
                units_received=received,
            )
        )
    report.recurring.sort(key=lambda p: (-p.cases, p.recipient_id, p.medicine_id))
    return report


def as_dict(r: DistrictReport) -> dict[str, Any]:
    from dataclasses import asdict

    return asdict(r)
