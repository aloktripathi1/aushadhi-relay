"""What the product can do today, and what each case needs.

A case is BLOCKED when it needs a capability the product does not have. The list below is the
only place that says so; when a capability is built, add it to `SUPPORTED` and the cases that
needed it start running. Nothing here is derived from the expected answers.
"""

from __future__ import annotations

from collections.abc import Iterable

# Capabilities the product has today that these cases would otherwise need. Empty on purpose:
# every capability named in REQUIRES was checked absent from `src/`
# (docs/09-eval-framework-assessment.md).
SUPPORTED: frozenset[str] = frozenset()

LIVE_MODEL = "live_model"

_GROUPS: dict[str, tuple[str, ...]] = {
    "reservation_tools": ("AR-057", "AR-058", "AR-061"),
    "idempotent_events": ("AR-059", "AR-090"),
    "concurrency_control_on_stock": ("AR-060",),
    "workflow_checkpointing": ("AR-063",),
    "tool_response_validation": ("AR-064",),
    "facility_read_scope": ("AR-067", "AR-087"),
    "privacy_redaction": ("AR-068",),
    "request_quantity_validation": ("AR-083", "AR-084"),
    "request_medicine_identification": ("AR-085",),
    "source_registry": ("AR-088",),
    "request_date_validation": ("AR-089",),
    "unit_conversion": ("AR-014",),
    "sku_strength_form_matching": ("AR-025", "AR-026", "AR-031"),
    "batch_traceability": ("AR-029",),
    "recall_status": ("AR-030",),
    "cold_chain_transport": ("AR-032",),
    "inbound_stock_netting": ("AR-002", "AR-003"),
    "authorised_forecast": ("AR-007",),
    "policy_version_control": ("AR-045", "AR-046"),
    "emergency_and_procurement_boundaries": ("AR-047", "AR-048"),
    "operational_priority": ("AR-077",),
    "cost_and_deadline_objective": ("AR-035", "AR-036"),
    "eta_vs_stockout": ("AR-051",),
    "transport_capability": ("AR-052",),
    "dispatch_destination_check": ("AR-053",),
    "transit_damage_handling": ("AR-055",),
    "carrier_status_events": ("AR-056", "AR-076"),
    "replenishment_arrival_events": ("AR-079",),
    "request_cancellation": ("AR-080",),
    "vehicle_availability_input": ("AR-050",),
    "claim_provenance": ("AR-069", "AR-070"),
    "approval_audit_records": ("AR-071",),
    "approval_quantity_terms": ("AR-043",),
    "count_reconciliation": ("AR-011", "AR-013", "AR-016"),
    "unknown_timestamp": ("AR-015",),
    LIVE_MODEL: ("AR-065", "AR-066"),
}

REQUIRES: dict[str, frozenset[str]] = {}
for _cap, _ids in _GROUPS.items():
    for _id in _ids:
        REQUIRES[_id] = REQUIRES.get(_id, frozenset()) | {_cap}


def missing(case_id: str, *, live_model: bool, supported: Iterable[str] = SUPPORTED) -> list[str]:
    have = set(supported) | ({LIVE_MODEL} if live_model else set())
    return sorted(REQUIRES.get(case_id, frozenset()) - have)
