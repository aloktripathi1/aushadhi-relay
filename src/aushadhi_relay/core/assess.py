"""Assess a reported shortage: is it real, how urgent, how much is needed."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from aushadhi_relay.core.consumption import UseEstimate, estimate_daily_use
from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.core.stock import ceil_to_pack, latest_readings, oldest_reading_age_days
from aushadhi_relay.domain import (
    Classification,
    IssueCode,
    OrderStatus,
    StockBatch,
    StockStatus,
    Urgency,
)
from aushadhi_relay.policy import Policy


@dataclass(frozen=True)
class ShortageAssessment:
    classification: Classification
    urgency: Urgency | None  # None when demand data is missing
    # None means "not computable": no demand data, or no demand at all (see `issues`/`calc`).
    reported_cover_days: float | None
    usable_qty: int
    need_qty: int
    use: UseEstimate | None
    reading_age_days: float | None
    issues: tuple[IssueCode, ...]
    calc: str  # human-readable arithmetic, for the evidence trail


def urgency_for(cover_days: float, policy: Policy) -> Urgency:
    if cover_days <= policy.urgency_critical_days:
        return Urgency.CRITICAL
    if cover_days <= policy.urgency_high_days:
        return Urgency.HIGH
    if cover_days <= policy.urgency_medium_days:
        return Urgency.MEDIUM
    return Urgency.LOW


def usable_at_recipient(readings: list[StockBatch], now: datetime) -> int:
    """Stock the recipient can use itself: not quarantined, not expired."""
    today = now.date()
    return sum(
        b.quantity
        for b in readings
        if b.status is StockStatus.AVAILABLE and not b.is_expired(today)
    )


def assess_shortage(inputs: CaseInputs, policy: Policy) -> ShortageAssessment:
    now, fac, med = inputs.now, inputs.recipient, inputs.medicine
    readings = latest_readings((b for b in inputs.stock if b.facility_id == fac.id), known_at=now)
    own_use = [c for c in inputs.consumption if c.facility_id == fac.id]
    use = estimate_daily_use(own_use, now=now, window_days=policy.consumption_window_days)
    age = oldest_reading_age_days(readings, now)
    usable = usable_at_recipient(readings, now)

    issues: set[IssueCode] = set()
    if not readings:
        issues.add(IssueCode.NO_STOCK_DATA)
    stale = age is not None and age > policy.freshness_days
    if stale:
        issues.add(IssueCode.STALE_READING)

    # Orders into the recipient: a receipt newer than our newest reading means the reading
    # is out of date; an open order past its due date is a delayed replenishment.
    newest_reading = max((b.provenance.as_of for b in readings), default=None)
    for o in (p for p in inputs.procurement if p.to_node_id == fac.id):
        if (
            newest_reading is not None
            and o.received_at is not None
            and o.received_at > newest_reading
            and o.status in (OrderStatus.RECEIVED, OrderStatus.PARTIALLY_RECEIVED)
        ):
            issues.add(IssueCode.UNRECORDED_RECEIPT)
        if o.status in (OrderStatus.OPEN, OrderStatus.PARTIALLY_RECEIVED) and o.expected_at < now:
            issues.add(IssueCode.OVERDUE_ORDER)
    suspicious = stale or IssueCode.UNRECORDED_RECEIPT in issues or not readings

    if use is None:
        issues.add(IssueCode.INSUFFICIENT_CONSUMPTION_DATA)
        return ShortageAssessment(
            Classification.ALERT_NEEDS_VERIFICATION,
            None,
            None,
            usable,
            0,
            None,
            age,
            _sorted(issues),
            "no consumption data in the window: cannot judge cover or need",
        )

    if use.avg_daily == 0:
        return ShortageAssessment(
            Classification.NO_SHORTAGE,
            Urgency.LOW,
            None,
            usable,
            0,
            use,
            age,
            _sorted(issues),
            "no demand in the window",
        )

    cover = usable / use.avg_daily
    shortage = cover <= policy.shortage_cover_days
    if shortage and suspicious:
        cls = Classification.ALERT_NEEDS_VERIFICATION
    elif shortage:
        cls = Classification.CONFIRMED_SHORTAGE
    else:
        cls = Classification.NO_SHORTAGE
    need = ceil_to_pack(policy.target_cover_days * use.avg_daily - usable, med.pack_size)
    if cls is Classification.NO_SHORTAGE:
        need = 0
    calc = (
        f"usable {usable} / {use.avg_daily:.1f} per day (last {use.window_days} days) = "
        f"{cover:.1f} days of cover; need = {policy.target_cover_days} d x "
        f"{use.avg_daily:.1f} - {usable} = {need} (whole packs of {med.pack_size})"
    )
    return ShortageAssessment(
        cls, urgency_for(cover, policy), cover, usable, need, use, age, _sorted(issues), calc
    )


def _sorted(issues: set[IssueCode]) -> tuple[IssueCode, ...]:
    return tuple(sorted(issues, key=lambda i: i.value))
