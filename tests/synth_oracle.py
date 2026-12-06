"""An independent re-derivation of ground truth from raw world data.

Deliberately simple and written separately from the hand-authored numbers in the scenarios:
if the two disagree, one of them is wrong. This is NOT the production calculator (M2 builds
that, and will be tested against the scenarios).
"""

from __future__ import annotations

import math
from datetime import timedelta

from aushadhi_relay.domain import Eligibility, IssueCode, StockStatus, Urgency
from aushadhi_relay.synth import World
from aushadhi_relay.synth.truth import ScenarioPolicy


def avg_daily_use(world: World, fac: str, med: str, window_days: int) -> float:
    recs = sorted(
        (c for c in world.consumption if c.facility_id == fac and c.medicine_id == med),
        key=lambda c: c.period_end,
    )
    k = window_days // 7
    last = recs[-k:]
    assert sum(r.days for r in last) == window_days, "records are weekly and aligned"
    return sum(r.quantity for r in last) / window_days


def _latest(world: World, fac: str, med: str):  # type: ignore[no-untyped-def]
    by_batch = {}
    for b in world.stock:
        if b.facility_id == fac and b.medicine_id == med:
            cur = by_batch.get(b.batch_no)
            if cur is None or b.provenance.as_of > cur.provenance.as_of:
                by_batch[b.batch_no] = b
    return list(by_batch.values())


def reading_age_days(world: World, fac: str, med: str) -> float:
    batches = _latest(world, fac, med)
    return max((world.now - b.provenance.as_of).total_seconds() / 86400 for b in batches)


def reported_cover_days(world: World, fac: str, med: str, pol: ScenarioPolicy) -> float:
    total = sum(b.quantity for b in _latest(world, fac, med) if b.status is StockStatus.AVAILABLE)
    return total / avg_daily_use(world, fac, med, pol.consumption_window_days)


def urgency(cover: float, pol: ScenarioPolicy) -> Urgency:
    if cover <= pol.urgency_critical_days:
        return Urgency.CRITICAL
    if cover <= pol.urgency_high_days:
        return Urgency.HIGH
    if cover <= pol.urgency_medium_days:
        return Urgency.MEDIUM
    return Urgency.LOW


def need(world: World, fac: str, med: str, pol: ScenarioPolicy, pack: int) -> int:
    use = avg_daily_use(world, fac, med, pol.consumption_window_days)
    have = sum(b.quantity for b in _latest(world, fac, med) if b.status is StockStatus.AVAILABLE)
    return max(0, math.ceil((pol.target_cover_days * use - have) / pack) * pack)


def transferable(
    world: World, fac: str, med: str, pol: ScenarioPolicy, pack: int
) -> tuple[int, set[IssueCode], Eligibility]:
    """Safe transferable quantity from `fac`, the issues met on the way, and eligibility."""
    issues: set[IssueCode] = set()
    horizon = world.now.date() + timedelta(days=pol.transit_days + pol.min_shelf_life_days)
    usable = 0
    for b in _latest(world, fac, med):
        if b.status is StockStatus.QUARANTINED:
            issues.add(IssueCode.QUARANTINED)
        elif b.expiry < horizon:
            issues.add(IssueCode.NEAR_EXPIRY)
        else:
            usable += b.quantity
    committed = sum(
        c.quantity for c in world.commitments if c.node_id == fac and c.medicine_id == med
    )
    if committed:
        issues.add(IssueCode.COMMITTED_STOCK)
    protect = math.ceil(
        avg_daily_use(world, fac, med, pol.consumption_window_days) * pol.source_protect_days
    )
    surplus = max(0, usable - committed - protect)
    qty = (surplus // pack) * pack
    if usable == 0 and not any(b.quantity for b in _latest(world, fac, med)):
        issues.add(IssueCode.NO_STOCK)
    elif qty == 0:
        issues.add(IssueCode.BELOW_PROTECTED_LEVEL)

    stale = reading_age_days(world, fac, med) > pol.freshness_days
    if stale:
        issues.add(IssueCode.STALE_READING)
    if qty == 0:  # nothing to give on the reported data, however old (matches production)
        elig = Eligibility.INELIGIBLE
    elif stale:
        elig = Eligibility.NEEDS_VERIFICATION
    else:
        elig = Eligibility.ELIGIBLE
    if qty > 0:
        issues.discard(IssueCode.BELOW_PROTECTED_LEVEL)
    return qty, issues, elig
