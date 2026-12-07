"""Rules-only root-cause heuristics (baseline B2).

Deliberately simple: each rule looks for one kind of evidence in structured records. The agent
(M4) must show it adds value beyond this. Note the limit: these rules only work when the
evidence is structured and unambiguous, which is exactly where real data is weakest.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from fractions import Fraction

from aushadhi_relay.core.assess import ShortageAssessment
from aushadhi_relay.core.consumption import estimate_daily_use
from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.domain import IssueCode, OrderStatus, RootCause
from aushadhi_relay.policy import Policy


@dataclass(frozen=True)
class CauseFinding:
    cause: RootCause
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class RootCauseAssessment:
    primary: RootCause
    findings: tuple[CauseFinding, ...]  # every cause with supporting evidence, in priority order


def infer_root_cause(
    inputs: CaseInputs, assessment: ShortageAssessment, policy: Policy
) -> RootCauseAssessment:
    fac, now = inputs.recipient.id, inputs.now
    orders = sorted(
        (p for p in inputs.procurement if p.to_node_id == fac), key=lambda p: p.ordered_at
    )
    findings: list[CauseFinding] = []

    # 1. A stock count that predates a receipt: the "shortage" may be a record problem.
    if IssueCode.UNRECORDED_RECEIPT in assessment.issues:
        newest = max(b.provenance.as_of for b in inputs.stock if b.facility_id == fac)
        ev = tuple(
            f"order {o.order_id} ({o.qty_received} units) received {o.received_at:%Y-%m-%d}, "
            f"after the last stock reading ({newest:%Y-%m-%d})"
            for o in orders
            if o.received_at is not None
            and o.received_at > newest
            and o.status in (OrderStatus.RECEIVED, OrderStatus.PARTIALLY_RECEIVED)
        )
        findings.append(CauseFinding(RootCause.RECORD_ERROR, ev))

    # 2. Recent use well above the preceding weeks.
    own = [c for c in inputs.consumption if c.facility_id == fac]
    recent = estimate_daily_use(own, now=now, window_days=policy.consumption_window_days)
    prior = estimate_daily_use(
        own,
        now=now - timedelta(days=policy.consumption_window_days),
        window_days=4 * policy.consumption_window_days,
    )
    if (
        recent
        and prior
        and prior.exact > 0
        and recent.exact >= Fraction(str(policy.spike_ratio)) * prior.exact  # exactly 2x counts
    ):
        findings.append(
            CauseFinding(
                RootCause.DEMAND_SPIKE,
                (
                    f"use rose from {prior.avg_daily:.1f}/day to {recent.avg_daily:.1f}/day "
                    f"(x{recent.avg_daily / prior.avg_daily:.1f}) over the last "
                    f"{policy.consumption_window_days} days",
                ),
            )
        )

    # 3. An order that should have arrived by now.
    overdue = [
        o
        for o in orders
        if o.status in (OrderStatus.OPEN, OrderStatus.PARTIALLY_RECEIVED) and o.expected_at < now
    ]
    if overdue:
        findings.append(
            CauseFinding(
                RootCause.DELAYED_REPLENISHMENT,
                tuple(
                    f"order {o.order_id} due {o.expected_at:%Y-%m-%d} is still {o.status.value} "
                    f"({(now - o.expected_at).days} days overdue)"
                    for o in overdue
                ),
            )
        )

    # 4. The last delivery was far smaller than one cycle of normal use.
    received = [o for o in orders if o.status is OrderStatus.RECEIVED]
    if received and assessment.use and assessment.use.avg_daily > 0:
        last = received[-1]
        expected = assessment.use.avg_daily * policy.order_cycle_days
        if last.qty_received < Fraction(str(policy.underdelivery_ratio)) * (
            assessment.use.exact * policy.order_cycle_days
        ):
            findings.append(
                CauseFinding(
                    RootCause.DISTRIBUTION_IMBALANCE,
                    (
                        f"last delivery {last.order_id} brought {last.qty_received} units; a "
                        f"{policy.order_cycle_days}-day cycle at current use needs ~{expected:.0f}",
                    ),
                )
            )

    primary = findings[0].cause if findings else RootCause.UNKNOWN
    return RootCauseAssessment(primary, tuple(findings))
