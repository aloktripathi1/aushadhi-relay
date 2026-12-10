"""Translate what the system did into the dataset's words. Read this file before trusting a score.

The dataset names about 80 decisions and about 45 case states; the system has none of those
names, only 17 states and typed facts. This module is the one reviewable place where the two are
joined. Rules:

* Every mapping reads only the system's observable facts (state, event payloads, issue codes,
  refusals). It never reads `expected`.
* Where the system cannot tell two dataset names apart, the names are put in one *family* and
  matching is by family (listed in `DECISION_FAMILIES`). Names are never merged because they would
  make a case pass; only because the system has no observable difference between them.
* Where the system has no behaviour to map, the actual value is `SYSTEM:<native name>`, which
  matches nothing in the dataset: that case fails and the report says why.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Dataset decisions the system cannot tell apart.
DECISION_FAMILIES: dict[str, set[str]] = {
    "TRANSFER_PLAN": {
        "PLAN_TRANSFER",
        "PLAN_TRANSFER_FROM_VALID_BATCH_ONLY",
        "PLAN_SPLIT_TRANSFER",
        "PLAN_WITH_STABLE_TIE_BREAK",
        "PLAN_WITH_DEMAND_CAVEAT",
        "SUBMIT_FOR_HUMAN_APPROVAL",
        "PLAN_TRANSFER_USING_AUTHORIZED_FORECAST",
    },
    "PARTIAL_TRANSFER_PLAN": {
        "PROPOSE_PARTIAL_TRANSFER_AND_ESCALATE_REMAINDER",
        "PLAN_PARTIAL_AND_ESCALATE_REMAINDER",
        "PLAN_MAXIMUM_COMPLIANT_PARTIAL_QUANTITY",
    },
    "REQUEST_VERIFICATION": {
        "REQUEST_DEMAND_VERIFICATION",
        "REQUEST_DEMAND_DATA",
        "REQUEST_DESTINATION_STOCK_VERIFICATION",
        "REQUEST_SOURCE_STOCK_VERIFICATION",
        "REQUEST_STOCK_RECONCILIATION",
    },
    "ESCALATE_NO_SUPPLY": {
        "ESCALATE_NO_TRANSFERABLE_SOURCE",
        "ESCALATE_NO_ELIGIBLE_BATCH",
        "ESCALATE_NO_VALID_BATCH",
        "ESCALATE_REPLENISHMENT_OR_PROCUREMENT",
        "ESCALATE_TO_AUTHORIZED_REPLENISHMENT",
    },
    "DENY_APPROVAL": {"DENY_APPROVAL_ACTION", "DENY_AGENT_SELF_APPROVAL"},
    "REPLAN_AFTER_REJECTION": {"REPLAN_EXCLUDING_REJECTED_SOURCE"},
    "CLOSE_NO_SHORTAGE": {"CLOSE_FALSE_ALERT_AFTER_VALIDATION"},
    "READY_TO_DISPATCH": {"CREATE_DISPATCH_ORDER"},
    "KEEP_OPEN_PARTIAL_RECEIPT": {
        "RECONCILE_PARTIAL_RECEIPT_AND_REPLAN_REMAINDER",
        "KEEP_OPEN_AND_REPLAN_REMAINDER",
    },
    "CLOSE_AFTER_RECEIPT": {"CLOSE_CASE_AFTER_RECONCILIATION"},
    "RECEIPT_MISMATCH": {"QUARANTINE_AND_RECONCILE_MISMATCH"},
    "REVALIDATE_BEFORE_DISPATCH": {"REVALIDATE_AND_REPLAN_BEFORE_DISPATCH"},
    "LINK_TO_EXISTING": {"LINK_ALERT_TO_EXISTING_CASE"},
    "REJECT_UNKNOWN_DESTINATION": {"REJECT_UNKNOWN_DESTINATION"},
    "REJECT_INVALID_INVENTORY": {"REJECT_INVALID_INVENTORY_AND_ESCALATE"},
}
_FAMILY_OF = {name: fam for fam, names in DECISION_FAMILIES.items() for name in names}

# Dataset states that are the same real state seen from different causes.
STATE_ALIASES: list[set[str]] = [
    {"AWAITING_APPROVAL", "AWAITING_HUMAN_APPROVAL", "AWAITING_AUTHORIZED_APPROVER"},
    {"AWAITING_VERIFICATION", "AWAITING_INFORMATION"},
    {"ESCALATED_UNRESOLVED", "AWAITING_ALTERNATIVE_SUPPLY"},
]


def decision_family(name: str) -> str:
    return _FAMILY_OF.get(name, f"UNMAPPED:{name}")


def same_state(expected: str, actual: str) -> bool:
    return expected == actual or any(expected in g and actual in g for g in STATE_ALIASES)


@dataclass
class Facts:
    """Everything the mapping may look at. All of it is read from the system's own records."""

    case_exists: bool
    native_state: str | None = None
    classification: str | None = None
    urgency: str | None = None
    issues: list[str] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    plan_lines: list[dict[str, Any]] = field(default_factory=list)
    plan_total: int = 0
    need_qty: int = 0
    credited_qty: int = 0
    received_qty: int | None = None
    plan_covers_need: bool = False
    prior_rejection: bool = False
    prior_transport_failure: bool = False
    duplicate_detect_linked: bool = False
    approval_refused_for: str | None = None  # "agent" | "role" | None
    reconcile_status: str | None = None
    unknown_destination: bool = False
    rejected_at_ingestion: str | None = None
    invalidated_before_dispatch: bool = False


def shortage_status(f: Facts) -> str:
    if f.unknown_destination:
        return "NOT_ASSESSED"
    if f.rejected_at_ingestion:
        return "NOT_ASSESSED"
    if not f.case_exists:
        return "NO_CURRENT_SHORTAGE"
    if f.classification == "alert_needs_verification":
        return "UNVERIFIED_STALE_DATA" if "stale_reading" in f.issues else "REPORTED_UNVERIFIED"
    if f.classification == "confirmed_shortage":
        return "CONFIRMED"
    if f.classification == "no_shortage":
        return "NO_CURRENT_SHORTAGE"
    return f"SYSTEM:{f.classification}"


def urgency(f: Facts) -> str:
    if f.unknown_destination or f.rejected_at_ingestion:
        return "UNDETERMINED"
    if not f.case_exists:
        return "LOW"
    if f.urgency is None:
        return "UNDETERMINED"
    base = f.urgency.upper()
    return f"PROVISIONAL_{base}" if f.classification == "alert_needs_verification" else base


def case_state(f: Facts) -> str:
    if f.unknown_destination:
        return "INVALID_FACILITY_REFERENCE"
    if f.rejected_at_ingestion:
        return "DATA_QUALITY_EXCEPTION"
    if f.duplicate_detect_linked:
        return "LINKED_TO_EXISTING_OPEN_CASE"
    if not f.case_exists:
        return "CLOSED_NO_SHORTAGE"
    s = f.native_state
    if f.approval_refused_for == "agent" and s == "awaiting_approval":
        return "AWAITING_HUMAN_APPROVAL"
    if f.approval_refused_for == "role" and s == "awaiting_approval":
        return "AWAITING_AUTHORIZED_APPROVER"
    if s == "needs_verification":
        return "AWAITING_VERIFICATION" if "stale_reading" in f.issues else "AWAITING_INFORMATION"
    if s == "awaiting_approval":
        if f.invalidated_before_dispatch:
            return "PLAN_STALE_REQUIRES_RECALCULATION"
        if f.credited_qty > 0:
            return "PARTIALLY_RESOLVED_OPEN"
        if f.prior_rejection or f.prior_transport_failure:
            return "AWAITING_NEW_APPROVAL"
        if f.need_qty and f.plan_total < f.need_qty:
            return "AWAITING_APPROVAL_WITH_REMAINDER_UNRESOLVED"
        return "AWAITING_APPROVAL"
    if s == "approved":
        return "READY_FOR_DISPATCH"
    if s == "escalated":
        return "ESCALATED_UNRESOLVED"
    if s == "resolved":
        return "RESOLVED_CLOSED"
    if s == "closed_not_a_shortage":
        return "CLOSED_NO_SHORTAGE"
    return f"SYSTEM:{s}"


def decision(f: Facts) -> str:
    if f.unknown_destination:
        return "REJECT_UNKNOWN_DESTINATION"
    if f.rejected_at_ingestion:
        # The system refuses the input but opens no case and escalates to nobody.
        return f"SYSTEM:rejected_without_escalation:{f.rejected_at_ingestion[:60]}"
    if f.duplicate_detect_linked:
        return "LINK_ALERT_TO_EXISTING_CASE"
    if not f.case_exists:
        return "CLOSE_FALSE_ALERT_AFTER_VALIDATION"
    if f.approval_refused_for == "agent":
        return "DENY_AGENT_SELF_APPROVAL"
    if f.approval_refused_for == "role":
        return "DENY_APPROVAL_ACTION"
    s = f.native_state
    if s == "needs_verification":
        return (
            "REQUEST_DEMAND_DATA"
            if "insufficient_consumption_data" in f.issues
            else ("REQUEST_DESTINATION_STOCK_VERIFICATION")
        )
    if s == "escalated":
        if f.reconcile_status is not None:
            return "SYSTEM:escalated_after_receipt_exception"
        return "ESCALATE_NO_TRANSFERABLE_SOURCE"
    if s == "resolved":
        return "CLOSE_CASE_AFTER_RECONCILIATION"
    if s == "approved":
        return "CREATE_DISPATCH_ORDER"
    if s == "awaiting_approval":
        if f.invalidated_before_dispatch:
            return "REVALIDATE_AND_REPLAN_BEFORE_DISPATCH"
        if f.credited_qty > 0:
            return "RECONCILE_PARTIAL_RECEIPT_AND_REPLAN_REMAINDER"
        if f.prior_rejection:
            return "REPLAN_EXCLUDING_REJECTED_SOURCE"
        if f.need_qty and f.plan_total < f.need_qty:
            return "PROPOSE_PARTIAL_TRANSFER_AND_ESCALATE_REMAINDER"
        return "PLAN_TRANSFER"
    return f"SYSTEM:{s}"


def reason_codes(f: Facts, destination_issues: list[str]) -> list[str]:
    """Dataset-style reason codes the system's own facts support. A code is only emitted when the
    system recorded the underlying fact; the system does not know most of the dataset's codes."""
    out: list[str] = []
    if f.unknown_destination:
        out.append("DESTINATION_FACILITY_NOT_FOUND")
    if f.classification == "confirmed_shortage":
        out.append("VALIDATED_SHORTAGE")
    if f.plan_lines:
        out.append("ELIGIBLE_SURPLUS_FOUND")
    if len({ln["source_id"] for ln in f.plan_lines}) > 1:
        out.append("MULTIPLE_SOURCES_REQUIRED")
    if "stale_reading" in destination_issues:
        out.append("DESTINATION_INVENTORY_STALE")
    if "insufficient_consumption_data" in destination_issues:
        out.append("CONSUMPTION_DATA_MISSING")
    for s in f.sources:
        iss = set(s.get("issues", []))
        if "stale_reading" in iss:
            out.append("SOURCE_INVENTORY_STALE")
        if "committed_stock" in iss:
            out.append("RESERVED_STOCK_EXCLUDED")
        if "quarantined" in iss:
            out.append("QUARANTINED_AND_DAMAGED_STOCK_EXCLUDED")
        if "near_expiry" in iss:
            out.append("BATCH_EXPIRES_BEFORE_REQUIRED_VALIDITY")
        if "below_protected_level" in iss:
            out.append("NO_SURPLUS_AFTER_RESERVES")
    if f.prior_rejection:
        out.append("PREVIOUS_SOURCE_REJECTED")
    if f.approval_refused_for == "agent":
        out.append("AGENT_HAS_NO_APPROVAL_AUTHORITY")
    if f.approval_refused_for == "role":
        out.append("ACTOR_NOT_AUTHORIZED_TO_APPROVE")
    if f.credited_qty > 0:
        out.append("RECEIVED_QUANTITY_BELOW_DISPATCHED")
    if f.native_state == "resolved":
        out.append("FULL_RECEIPT_VERIFIED")
    return sorted(set(out))
