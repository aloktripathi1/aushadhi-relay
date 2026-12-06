"""Independent plan verifier (P2: LLM proposes, code verifies).

Given an option and the raw case inputs, this re-checks every safety and feasibility rule from
scratch. It trusts nothing in the option except the lines themselves (source, batch, quantity).
Whoever produced the option (the rules planner now, an LLM-assisted planner later) must pass
through here before a plan can reach a human approver.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum

from aushadhi_relay.core.assess import assess_shortage
from aushadhi_relay.core.consumption import estimate_daily_use
from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.core.options import ResolutionOption
from aushadhi_relay.core.stock import latest_readings, oldest_reading_age_days
from aushadhi_relay.domain import StockStatus
from aushadhi_relay.policy import Policy


class ViolationCode(StrEnum):
    NON_POSITIVE_QUANTITY = "non_positive_quantity"
    UNKNOWN_BATCH = "unknown_batch"
    NOT_PACK_MULTIPLE = "not_pack_multiple"
    EXCEEDS_BATCH = "exceeds_batch"
    BATCH_NOT_USABLE = "batch_not_usable"
    SOURCE_BELOW_PROTECTED = "source_below_protected"
    OVER_ALLOCATION = "over_allocation"
    STALE_SOURCE_UNFLAGGED = "stale_source_unflagged"
    SELF_TRANSFER = "self_transfer"
    DUPLICATE_LINE = "duplicate_line"
    INCONSISTENT_TOTALS = "inconsistent_totals"
    NO_DEMAND_DATA = "no_demand_data"


@dataclass(frozen=True)
class Violation:
    code: ViolationCode
    message: str
    source_id: str | None = None


def verify_option(
    option: ResolutionOption, inputs: CaseInputs, policy: Policy
) -> tuple[Violation, ...]:
    now, pack = inputs.now, inputs.medicine.pack_size
    horizon = now.date() + timedelta(days=policy.transit_days + policy.min_shelf_life_days)
    out: list[Violation] = []

    def bad(code: ViolationCode, msg: str, src: str | None = None) -> None:
        out.append(Violation(code, msg, src))

    if option.total_qty != sum(line.quantity for line in option.lines):
        bad(ViolationCode.INCONSISTENT_TOTALS, "option total differs from the sum of its lines")

    taken: dict[str, int] = defaultdict(int)
    seen: set[tuple[str, str]] = set()
    for line in option.lines:
        key = (line.source_id, line.batch_no)
        if key in seen:
            bad(ViolationCode.DUPLICATE_LINE, f"batch {line.batch_no} listed twice", line.source_id)
        seen.add(key)
        if line.source_id == inputs.recipient.id:
            bad(ViolationCode.SELF_TRANSFER, "source is the recipient", line.source_id)
        if line.quantity <= 0:
            bad(
                ViolationCode.NON_POSITIVE_QUANTITY,
                f"{line.batch_no}: quantity {line.quantity}",
                line.source_id,
            )
            continue
        if line.quantity % pack:
            bad(
                ViolationCode.NOT_PACK_MULTIPLE,
                f"{line.batch_no}: {line.quantity} not a multiple of {pack}",
                line.source_id,
            )
        readings = latest_readings(
            (b for b in inputs.stock if b.facility_id == line.source_id), known_at=now
        )
        batch = next((b for b in readings if b.batch_no == line.batch_no), None)
        if batch is None:
            bad(ViolationCode.UNKNOWN_BATCH, f"no reading of batch {line.batch_no}", line.source_id)
            continue
        if line.quantity > batch.quantity:
            bad(
                ViolationCode.EXCEEDS_BATCH,
                f"{line.batch_no}: {line.quantity} > {batch.quantity} on hand",
                line.source_id,
            )
        if batch.status is not StockStatus.AVAILABLE or batch.expiry < horizon:
            bad(
                ViolationCode.BATCH_NOT_USABLE,
                f"{line.batch_no}: quarantined, expired or too close to expiry",
                line.source_id,
            )
        taken[line.source_id] += line.quantity

    # Each source must keep what it has committed plus its own protected level.
    for src, qty in taken.items():
        readings = latest_readings((b for b in inputs.stock if b.facility_id == src), known_at=now)
        good = sum(
            b.quantity
            for b in readings
            if b.status is StockStatus.AVAILABLE and b.expiry >= horizon
        )
        committed = sum(
            c.quantity
            for c in inputs.commitments
            if c.node_id == src and (c.until is None or c.until > now)
        )
        use = estimate_daily_use(
            (c for c in inputs.consumption if c.facility_id == src),
            now=now,
            window_days=policy.consumption_window_days,
        )
        facility = inputs.facilities[src]
        if use is None:
            bad(
                ViolationCode.NO_DEMAND_DATA,
                f"{src}: cannot size protected level without demand data",
                src,
            )
            continue
        protected = math.ceil(use.avg_daily * policy.protect_days[facility.type])
        if good - qty < committed + protected:
            bad(
                ViolationCode.SOURCE_BELOW_PROTECTED,
                f"{src} would hold {good - qty} usable units, below committed "
                f"{committed} + protected {protected}",
                src,
            )
        age = oldest_reading_age_days(readings, now)
        if (
            age is not None
            and age > policy.freshness_days
            and src not in option.requires_verification
        ):
            bad(
                ViolationCode.STALE_SOURCE_UNFLAGGED,
                f"{src}: reading is {age:.0f} days old but not flagged for verification",
                src,
            )

    need = assess_shortage(inputs, policy).need_qty
    total = sum(taken.values())
    if total > need:
        bad(ViolationCode.OVER_ALLOCATION, f"plan moves {total} units but only {need} are needed")
    return tuple(out)
