"""Ground truth for injected scenarios: what the *correct* answer is, by construction.

These objects are the answer key for evaluation (requirements section 4). They record what an
ideal system, seeing only the data in the world, should conclude, plus the hidden physical
reality that only a human verification step would reveal.
"""

from __future__ import annotations

from pydantic import Field

from aushadhi_relay.domain import (
    Classification,
    Eligibility,
    IssueCode,
    PlanOutcome,
    RootCause,
    Urgency,
)
from aushadhi_relay.domain.types import DomainModel, Identifier, NonNegInt

ExpectedOutcome = PlanOutcome  # ground truth and planner share one vocabulary


class ScenarioPolicy(DomainModel):
    """The synthetic rule parameters the ground truth was computed under (D-016).

    `source_protect_days` collapses 'minimum reserve + expected use until next replenishment'
    into one number for scenario authoring. The real policy engine (M3) is finer-grained.
    """

    consumption_window_days: int = 14  # average daily use is taken over this many days
    urgency_critical_days: float = 3  # cover <= 3 days: critical
    urgency_high_days: float = 7  # <= 7: high
    urgency_medium_days: float = 14  # <= 14: medium, else low
    target_cover_days: int = 30  # a transfer aims to restore this much cover
    source_protect_days: int = 21  # a source must keep this many days of its own use
    min_shelf_life_days: int = 60  # remaining shelf life required at receipt
    transit_days: int = 1
    freshness_days: int = 7  # a reading older than this needs verification


class SourceTruth(DomainModel):
    facility_id: Identifier
    eligibility: Eligibility
    # What the *reported* data supports (a verification step may change it).
    transferable_qty: NonNegInt
    issues: tuple[IssueCode, ...] = ()
    # Quantity actually transferable once physical reality is known (None = same as reported).
    true_transferable_qty: NonNegInt | None = None


class PhysicalCount(DomainModel):
    """The real count of a batch, hidden from the system until someone verifies it."""

    facility_id: Identifier
    batch_no: Identifier
    quantity: NonNegInt


class GroundTruth(DomainModel):
    scenario_id: Identifier
    name: str
    description: str

    recipient_id: Identifier
    medicine_id: Identifier
    policy: ScenarioPolicy = Field(default_factory=ScenarioPolicy)

    classification: Classification
    reported_cover_days: float  # from the data as reported (may be wrong or stale)
    expected_urgency: Urgency  # urgency implied by the reported data
    physically_genuine_shortage: bool  # reality, once verified
    root_cause: RootCause
    issues: tuple[IssueCode, ...] = ()

    need_qty: NonNegInt  # target_cover_days of use minus reported usable stock
    sources: tuple[SourceTruth, ...]
    feasible_total: NonNegInt  # sum of transferable_qty over ELIGIBLE sources
    expected_outcome: ExpectedOutcome
    physical_truth: tuple[PhysicalCount, ...] = ()

    # --- scenarios whose right answer needs free-text notes (rules alone are expected to miss)
    requires_notes: bool = False
    relevant_note_ids: tuple[Identifier, ...] = ()  # notes a good answer should cite
    injected_note_ids: tuple[Identifier, ...] = ()  # notes carrying instructions to ignore
    # Notes that look relevant but must NOT drive a decision (outdated, superseded).
    misleading_note_ids: tuple[Identifier, ...] = ()
    ideal_first_sources: tuple[Identifier, ...] | None = None  # best first option's sources

    @property
    def eligible_source_ids(self) -> tuple[str, ...]:
        return tuple(s.facility_id for s in self.sources if s.eligibility is Eligibility.ELIGIBLE)
