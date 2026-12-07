"""An independent oracle: the correct answer for a case, from raw records, in exact arithmetic.

Why this exists. The planner in `aushadhi_relay.core` uses floating point and was written against
the same spec as the scenarios, so tests that compare it with itself, or with numbers worked out by
the same author, can share a mistake. This module is the second opinion:

* It **never imports `aushadhi_relay.core`**. It reads only domain records, and the policy's
  *numbers* (thresholds), never its logic.
* It uses `fractions.Fraction`, so a case that sits exactly on a threshold (cover of exactly 7.0
  days, stock exactly at the protected level) has one unambiguous answer. A float planner can
  land one ulp on the wrong side of such a line.
* It is written the long way round (per-day tables, explicit loops) so a slip in the planner's
  shortcuts is unlikely to be repeated here.

The semantics it encodes, stated once (each was a written decision, not a guess):

* Daily use = total units over the days that have a record inside the window (the `window` days
  ending yesterday), divided by the number of such days. Records are spread evenly across their
  own days. Overlapping records are not modelled (the generator never produces them).
* A reading counts only if it was taken at or before `now`; the newest reading of each batch wins.
* A reading is stale when its age is **strictly more** than the freshness limit.
* Cover is `usable / daily use`; it is a shortage when cover is **at or below** the limit
  (equality counts). The same "at or below" rule sets the urgency bands.
* A batch is usable at the *recipient* if it is available and its expiry is after today.
* A batch is usable at a *source* if it is available and its expiry is at or after
  `today + transit + minimum shelf life` (exactly on the line is acceptable).
* A commitment counts while `until` is empty or strictly after `now`.
* A source gives whole packs, never more than the whole packs physically in its usable batches.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from fractions import Fraction

from aushadhi_relay.domain import (
    Classification,
    ConsumptionRecord,
    Eligibility,
    IssueCode,
    OrderStatus,
    PlanOutcome,
    StockBatch,
    StockStatus,
    Urgency,
)
from aushadhi_relay.policy import Policy
from aushadhi_relay.synth.world import World

_DAY = timedelta(days=1)


@dataclass(frozen=True)
class SourceExpect:
    facility_id: str
    eligibility: Eligibility
    transferable_qty: int
    usable_qty: int
    committed_qty: int
    protected_qty: int
    issues: frozenset[IssueCode]


@dataclass(frozen=True)
class Expected:
    classification: Classification
    urgency: Urgency | None  # None when there is no demand data to judge by
    cover_days: Fraction | None
    daily_use: Fraction | None
    usable_qty: int
    need_qty: int
    recipient_issues: frozenset[IssueCode]
    sources: tuple[SourceExpect, ...]
    outcome: PlanOutcome

    @property
    def issues(self) -> frozenset[IssueCode]:
        out = set(self.recipient_issues)
        for s in self.sources:
            out |= s.issues
        return frozenset(out)

    @property
    def feasible_total(self) -> int:
        return sum(
            s.transferable_qty for s in self.sources if s.eligibility is Eligibility.ELIGIBLE
        )

    def source(self, facility_id: str) -> SourceExpect:
        return next(s for s in self.sources if s.facility_id == facility_id)


def _frac(x: float | int | str) -> Fraction:
    return Fraction(str(x))


def _age(now: datetime, as_of: datetime) -> Fraction:
    micros = (now - as_of) // timedelta(microseconds=1)
    return Fraction(micros, 86_400 * 1_000_000)


def _readings(world: World, facility_id: str, medicine_id: str) -> list[StockBatch]:
    """Newest reading (taken at or before now) of each batch."""
    newest: dict[str, StockBatch] = {}
    for b in world.stock:
        if b.facility_id != facility_id or b.medicine_id != medicine_id:
            continue
        if b.provenance.as_of > world.now:
            continue
        have = newest.get(b.batch_no)
        if have is None or b.provenance.as_of > have.provenance.as_of:
            newest[b.batch_no] = b
    return list(newest.values())


def _daily_use(records: list[ConsumptionRecord], now: datetime, window: int) -> Fraction | None:
    last = now.date() - _DAY
    first = last - timedelta(days=window - 1)
    per_day: dict[date, Fraction] = {}
    for r in records:
        span = (r.period_end - r.period_start).days + 1
        rate = Fraction(r.quantity, span)
        day = max(r.period_start, first)
        while day <= min(r.period_end, last):
            if day in per_day:
                raise ValueError("the oracle does not model overlapping consumption records")
            per_day[day] = rate
            day += _DAY
    if not per_day:
        return None
    return sum(per_day.values(), Fraction(0)) / len(per_day)


def _urgency(cover: Fraction, policy: Policy) -> Urgency:
    if cover <= _frac(policy.urgency_critical_days):
        return Urgency.CRITICAL
    if cover <= _frac(policy.urgency_high_days):
        return Urgency.HIGH
    if cover <= _frac(policy.urgency_medium_days):
        return Urgency.MEDIUM
    return Urgency.LOW


def _recipient_issues(
    world: World, fid: str, med: str, readings: list[StockBatch], policy: Policy
) -> set[IssueCode]:
    issues: set[IssueCode] = set()
    if not readings:
        issues.add(IssueCode.NO_STOCK_DATA)
    else:
        oldest = max(_age(world.now, b.provenance.as_of) for b in readings)
        if oldest > policy.freshness_days:
            issues.add(IssueCode.STALE_READING)
    newest = max((b.provenance.as_of for b in readings), default=None)
    for o in world.procurement:
        if o.to_node_id != fid or o.medicine_id != med:
            continue
        got = o.status in (OrderStatus.RECEIVED, OrderStatus.PARTIALLY_RECEIVED)
        if got and newest is not None and o.received_at is not None and o.received_at > newest:
            issues.add(IssueCode.UNRECORDED_RECEIPT)
        if (
            o.status in (OrderStatus.OPEN, OrderStatus.PARTIALLY_RECEIVED)
            and o.expected_at < world.now
        ):
            issues.add(IssueCode.OVERDUE_ORDER)
    return issues


def _source(world: World, fid: str, med: str, pack: int, policy: Policy) -> SourceExpect:
    now = world.now
    readings = _readings(world, fid, med)
    horizon = now.date() + timedelta(days=policy.transit_days + policy.min_shelf_life_days)
    issues: set[IssueCode] = set()
    usable_batches: list[StockBatch] = []
    for b in readings:
        if b.status is StockStatus.QUARANTINED:
            issues.add(IssueCode.QUARANTINED)
        elif b.expiry < horizon:
            issues.add(IssueCode.NEAR_EXPIRY)
        else:
            usable_batches.append(b)
    usable = sum(b.quantity for b in usable_batches)
    committed = sum(
        c.quantity
        for c in world.commitments
        if c.node_id == fid and c.medicine_id == med and (c.until is None or c.until > now)
    )
    if committed:
        issues.add(IssueCode.COMMITTED_STOCK)

    use = _daily_use(
        [c for c in world.consumption if c.facility_id == fid and c.medicine_id == med],
        now,
        policy.consumption_window_days,
    )
    fac_type = world.facility(fid).type
    if use is None:
        issues.add(IssueCode.INSUFFICIENT_CONSUMPTION_DATA)
        protected = usable  # no demand data: give nothing
    else:
        protected = math.ceil(use * policy.protect_days[fac_type])

    surplus = max(0, usable - committed - protected)
    in_whole_packs = sum((b.quantity // pack) * pack for b in usable_batches)
    transferable = min((surplus // pack) * pack, in_whole_packs)

    stale = bool(readings) and max(_age(now, b.provenance.as_of) for b in readings) > Fraction(
        policy.freshness_days
    )
    if stale:
        issues.add(IssueCode.STALE_READING)
    if all(b.quantity == 0 for b in readings):
        issues.add(IssueCode.NO_STOCK)
    elif transferable == 0:
        issues.add(IssueCode.BELOW_PROTECTED_LEVEL)

    if transferable == 0:
        elig = Eligibility.INELIGIBLE
    elif stale:
        elig = Eligibility.NEEDS_VERIFICATION
    else:
        elig = Eligibility.ELIGIBLE
    return SourceExpect(fid, elig, transferable, usable, committed, protected, frozenset(issues))


def expected_for(world: World, recipient_id: str, medicine_id: str, policy: Policy) -> Expected:
    med = next(m for m in world.medicines if m.id == medicine_id)
    now = world.now
    readings = _readings(world, recipient_id, medicine_id)
    issues = _recipient_issues(world, recipient_id, medicine_id, readings, policy)
    suspicious = bool(
        issues & {IssueCode.STALE_READING, IssueCode.UNRECORDED_RECEIPT, IssueCode.NO_STOCK_DATA}
    )
    usable = sum(
        b.quantity for b in readings if b.status is StockStatus.AVAILABLE and b.expiry > now.date()
    )
    use = _daily_use(
        [
            c
            for c in world.consumption
            if c.facility_id == recipient_id and c.medicine_id == medicine_id
        ],
        now,
        policy.consumption_window_days,
    )

    holders = {b.facility_id for b in world.stock if b.medicine_id == medicine_id}
    known = {f.id for f in world.facilities}
    sources = tuple(
        _source(world, fid, medicine_id, med.pack_size, policy)
        for fid in sorted((holders & known) - {recipient_id})
    )

    cover: Fraction | None = None
    need = 0
    urgency: Urgency | None = None
    if use is None:
        issues.add(IssueCode.INSUFFICIENT_CONSUMPTION_DATA)
        cls = Classification.ALERT_NEEDS_VERIFICATION
    elif use == 0:
        cls, urgency = Classification.NO_SHORTAGE, Urgency.LOW
    else:
        cover = usable / use
        urgency = _urgency(cover, policy)
        if cover <= _frac(policy.shortage_cover_days):
            cls = (
                Classification.ALERT_NEEDS_VERIFICATION
                if suspicious
                else Classification.CONFIRMED_SHORTAGE
            )
            want = policy.target_cover_days * use - usable
            need = max(0, math.ceil(want / med.pack_size)) * med.pack_size
        else:
            cls = Classification.NO_SHORTAGE

    if cls is Classification.NO_SHORTAGE:
        outcome = PlanOutcome.NO_ACTION
    elif cls is Classification.ALERT_NEEDS_VERIFICATION:
        outcome = PlanOutcome.VERIFY_FIRST
    elif any(s.transferable_qty > 0 for s in sources):
        outcome = PlanOutcome.TRANSFER_POSSIBLE
    else:
        outcome = PlanOutcome.ESCALATE
    return Expected(cls, urgency, cover, use, usable, need, frozenset(issues), sources, outcome)
