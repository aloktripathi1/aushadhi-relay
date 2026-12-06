"""Policy parameters as versioned data, not code (P8, NFR-CFG-01).

A `Policy` holds every threshold the deterministic core uses. The shipped file is SYNTHETIC
(D-016): plausible but invented. A real rule set would be another file with
`provenance: official` and a citation, loaded the same way, with no code change.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from aushadhi_relay.domain import FacilityType, Role
from aushadhi_relay.domain.types import DomainModel, Identifier, PosInt


class PolicyProvenance(StrEnum):
    SYNTHETIC = "synthetic"
    OFFICIAL = "official"


class ApproverRule(DomainModel):
    """One row of the approver matrix. A rule matches when *all* its criteria hold."""

    rule_id: Identifier
    description: str = Field(min_length=1)
    min_total_qty_exclusive: int | None = Field(default=None, ge=0)  # matches if total > this
    involves_warehouse: bool | None = None  # None = don't care
    only_source_types: tuple[FacilityType, ...] | None = None  # every source is one of these
    approver: Role

    @property
    def is_catch_all(self) -> bool:
        return (
            self.min_total_qty_exclusive is None
            and self.involves_warehouse is None
            and self.only_source_types is None
        )


class Policy(DomainModel):
    policy_id: Identifier
    version: str = Field(min_length=1)
    provenance: PolicyProvenance
    citation: str = Field(min_length=1)

    # --- reading consumption and judging urgency
    consumption_window_days: PosInt
    urgency_critical_days: float = Field(gt=0)
    urgency_high_days: float = Field(gt=0)
    urgency_medium_days: float = Field(gt=0)
    shortage_cover_days: float = Field(gt=0)  # cover at or below this is a shortage

    # --- sizing a transfer
    target_cover_days: PosInt
    # Days of its own use a source must keep (minimum reserve + use until next resupply).
    protect_days: dict[FacilityType, PosInt]
    min_shelf_life_days: PosInt  # remaining shelf life required at receipt
    transit_days: PosInt  # conservative fixed transit used in the shelf-life check
    freshness_days: PosInt  # a stock reading older than this needs verification

    # --- logistics estimate (informational: delivery time, not eligibility)
    transport_speed_kmh: float = Field(gt=0)
    handling_hours: float = Field(ge=0)
    max_options: PosInt

    # --- root-cause heuristics
    spike_ratio: float = Field(gt=1)  # recent use / prior use at or above this = demand spike
    order_cycle_days: PosInt  # an order is expected to cover this many days of use
    underdelivery_ratio: float = Field(gt=0, lt=1)  # received < ratio * expected = under-supply

    # --- who must approve (first matching rule wins; the last must match everything)
    approver_rules: tuple[ApproverRule, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not self.urgency_critical_days < self.urgency_high_days < self.urgency_medium_days:
            raise ValueError("urgency thresholds must increase: critical < high < medium")
        missing = set(FacilityType) - set(self.protect_days)
        if missing:
            raise ValueError(
                f"protect_days missing facility types: {sorted(m.value for m in missing)}"
            )
        ids = [r.rule_id for r in self.approver_rules]
        if len(set(ids)) != len(ids):
            raise ValueError("approver rule ids must be unique")
        if not self.approver_rules[-1].is_catch_all:
            raise ValueError("the last approver rule must be a catch-all")
        if any(r.is_catch_all for r in self.approver_rules[:-1]):
            raise ValueError("a catch-all approver rule may only be last")
        return self
