"""Where is a medicine, and how safe is it to lean on? One row per facility (FR-RPT-03).

Everything here comes from the same functions the planner uses (`assess_source`), so the
availability view can never disagree with a plan about how much a facility could give.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from aushadhi_relay.core.assess import urgency_for
from aushadhi_relay.core.eligibility import assess_source
from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.core.stock import latest_readings
from aushadhi_relay.domain import FacilityType
from aushadhi_relay.policy import Policy

_ORDER = {
    FacilityType.WAREHOUSE: 0,
    FacilityType.DISTRICT_HOSPITAL: 1,
    FacilityType.CHC: 2,
    FacilityType.PHC: 3,
}


@dataclass(frozen=True)
class AvailabilityRow:
    facility_id: str
    facility_type: FacilityType
    reported_qty: int  # every non-expired reading, as the facility reported it
    usable_qty: int  # not quarantined, enough shelf life left to be moved
    committed_qty: int
    protected_qty: int
    transferable_qty: int  # what it could give today, in whole packs
    daily_use: float | None
    cover_days: float | None  # usable stock over its own daily use
    reading_age_days: float | None
    status: str  # out | critical | high | medium | ok | no_data
    eligibility: str  # eligible | needs_verification | ineligible (as a source)
    issues: tuple[str, ...]


def district_availability(inputs: CaseInputs, policy: Policy) -> list[AvailabilityRow]:
    """Rows for every facility that holds or uses this medicine, warehouse first."""
    rows: list[AvailabilityRow] = []
    having = {b.facility_id for b in inputs.stock} | {c.facility_id for c in inputs.consumption}
    for facility in inputs.facilities.values():
        if facility.id not in having:
            continue
        a = assess_source(inputs, facility, policy)
        readings = latest_readings(
            (b for b in inputs.stock if b.facility_id == facility.id), known_at=inputs.now
        )
        reported = sum(b.quantity for b in readings if b.expiry > inputs.now.date())
        cover_exact = (
            Fraction(a.usable_qty) / a.use.exact if a.use is not None and a.use.exact > 0 else None
        )
        if reported == 0:
            status = "out"
        elif cover_exact is None:
            status = "no_data"
        elif cover_exact > Fraction(str(policy.shortage_cover_days)):
            status = "ok"
        else:
            status = urgency_for(cover_exact, policy).value
        rows.append(
            AvailabilityRow(
                facility_id=facility.id,
                facility_type=facility.type,
                reported_qty=reported,
                usable_qty=a.usable_qty,
                committed_qty=a.committed_qty,
                protected_qty=a.protected_qty,
                transferable_qty=a.transferable_qty,
                daily_use=a.use.avg_daily if a.use is not None else None,
                cover_days=float(cover_exact) if cover_exact is not None else None,
                reading_age_days=a.reading_age_days,
                status=status,
                eligibility=a.eligibility.value,
                issues=tuple(i.value for i in a.issues),
            )
        )
    rows.sort(key=lambda r: (_ORDER[r.facility_type], r.facility_id))
    return rows
