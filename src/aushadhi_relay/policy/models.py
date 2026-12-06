"""Policy parameters as versioned data, not code (P8, NFR-CFG-01).

A `Policy` holds every threshold the deterministic core uses. The shipped file is SYNTHETIC
(D-016): plausible but invented. A real rule set would be another file with
`provenance: official` and a citation, loaded the same way, with no code change.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from aushadhi_relay.domain import FacilityType
from aushadhi_relay.domain.types import DomainModel, Identifier, PosInt


class PolicyProvenance(StrEnum):
    SYNTHETIC = "synthetic"
    OFFICIAL = "official"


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

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not self.urgency_critical_days < self.urgency_high_days < self.urgency_medium_days:
            raise ValueError("urgency thresholds must increase: critical < high < medium")
        missing = set(FacilityType) - set(self.protect_days)
        if missing:
            raise ValueError(
                f"protect_days missing facility types: {sorted(m.value for m in missing)}"
            )
        return self
