"""Decide how much a candidate source can safely give, showing every step.

A source is never assumed eligible (brief section 7). We count only stock that is usable
(not quarantined, enough shelf life left at receipt), subtract what is already committed and
what the source must keep for its own patients, and round down to whole packs.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from aushadhi_relay.core.consumption import UseEstimate, estimate_daily_use
from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.core.stock import floor_to_pack, latest_readings, oldest_reading_age_days
from aushadhi_relay.domain import (
    Eligibility,
    Facility,
    IssueCode,
    StockBatch,
    StockStatus,
)
from aushadhi_relay.policy import Policy


@dataclass(frozen=True)
class BatchDecision:
    batch_no: str
    quantity: int
    expiry: str
    usable: bool
    reason: IssueCode | None  # why it was excluded


@dataclass(frozen=True)
class SourceAssessment:
    facility: Facility
    eligibility: Eligibility
    usable_qty: int
    committed_qty: int
    protected_qty: int
    surplus_qty: int
    transferable_qty: int
    issues: tuple[IssueCode, ...]
    batches: tuple[BatchDecision, ...]
    usable_batches: tuple[StockBatch, ...]  # shelf-life-OK batches, for allocation
    reading_age_days: float | None
    use: UseEstimate | None
    calc: str


def classify_batches(
    readings: Sequence[StockBatch], now: datetime, policy: Policy
) -> tuple[tuple[BatchDecision, ...], tuple[StockBatch, ...]]:
    horizon = now.date() + timedelta(days=policy.transit_days + policy.min_shelf_life_days)
    decisions: list[BatchDecision] = []
    usable: list[StockBatch] = []
    for b in readings:
        reason: IssueCode | None = None
        if b.status is StockStatus.QUARANTINED:
            reason = IssueCode.QUARANTINED
        elif b.expiry < horizon:
            reason = IssueCode.NEAR_EXPIRY
        else:
            usable.append(b)
        decisions.append(
            BatchDecision(b.batch_no, b.quantity, b.expiry.isoformat(), reason is None, reason)
        )
    return tuple(decisions), tuple(usable)


def assess_source(inputs: CaseInputs, facility: Facility, policy: Policy) -> SourceAssessment:
    now, med = inputs.now, inputs.medicine
    readings = latest_readings(
        (b for b in inputs.stock if b.facility_id == facility.id), known_at=now
    )
    decisions, usable_batches = classify_batches(readings, now, policy)
    usable = sum(b.quantity for b in usable_batches)
    committed = sum(
        c.quantity
        for c in inputs.commitments
        if c.node_id == facility.id and (c.until is None or c.until > now)
    )
    use = estimate_daily_use(
        (c for c in inputs.consumption if c.facility_id == facility.id),
        now=now,
        window_days=policy.consumption_window_days,
    )

    issues: set[IssueCode] = {d.reason for d in decisions if d.reason is not None}
    if committed:
        issues.add(IssueCode.COMMITTED_STOCK)

    if use is None:
        # Without demand data we cannot size what the source must keep: give nothing.
        issues.add(IssueCode.INSUFFICIENT_CONSUMPTION_DATA)
        protected = usable
    else:
        protected = math.ceil(use.avg_daily * policy.protect_days[facility.type])
    surplus = max(0, usable - committed - protected)
    allocatable = sum(floor_to_pack(b.quantity, med.pack_size) for b in usable_batches)
    transferable = min(floor_to_pack(surplus, med.pack_size), allocatable)

    age = oldest_reading_age_days(readings, now)
    stale = age is not None and age > policy.freshness_days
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
    if transferable > 0:
        issues.discard(IssueCode.BELOW_PROTECTED_LEVEL)

    calc = (
        f"usable {usable} - committed {committed} - protected {protected} "
        f"({policy.protect_days[facility.type]} d of own use) = surplus {surplus}; "
        f"whole packs of {med.pack_size} -> {transferable}"
    )
    return SourceAssessment(
        facility=facility,
        eligibility=elig,
        usable_qty=usable,
        committed_qty=committed,
        protected_qty=protected,
        surplus_qty=surplus,
        transferable_qty=transferable,
        issues=tuple(sorted(issues, key=lambda i: i.value)),
        batches=decisions,
        usable_batches=usable_batches,
        reading_age_days=age,
        use=use,
        calc=calc,
    )


def candidate_sources(inputs: CaseInputs) -> list[Facility]:
    """Facilities other than the recipient that hold any reading of the medicine."""
    ids = {b.facility_id for b in inputs.stock} - {inputs.recipient.id}
    return [inputs.facilities[i] for i in sorted(ids) if i in inputs.facilities]
