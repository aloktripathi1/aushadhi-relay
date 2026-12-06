"""Closed vocabularies used across the domain."""

from enum import StrEnum


class FacilityType(StrEnum):
    """Tier of a node in the district supply network (highest to lowest)."""

    WAREHOUSE = "warehouse"  # district medical store / warehouse
    DISTRICT_HOSPITAL = "district_hospital"
    CHC = "chc"  # Community Health Centre
    PHC = "phc"  # Primary Health Centre


class Criticality(StrEnum):
    """How harmful a stock-out of this medicine is. Drives urgency, not clinical choices."""

    LIFE_SAVING = "life_saving"
    ESSENTIAL = "essential"
    STANDARD = "standard"


class StockStatus(StrEnum):
    """Physical/administrative state of a batch (expiry is derived from the date, not stored)."""

    AVAILABLE = "available"
    QUARANTINED = "quarantined"


class ProvenanceKind(StrEnum):
    """How much we should trust where a fact came from, weakest to strongest."""

    SYNTHETIC = "synthetic"  # generated for development/evaluation. Never real.
    REPORTED = "reported"  # reported by a facility/system, not independently checked
    DERIVED = "derived"  # computed by us from other facts
    VERIFIED = "verified"  # confirmed by a responsible human (e.g. physical count)


class OrderStatus(StrEnum):
    OPEN = "open"
    PARTIALLY_RECEIVED = "partially_received"
    RECEIVED = "received"
    CANCELLED = "cancelled"


class Urgency(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Eligibility(StrEnum):
    """Whether a candidate source may supply stock (never assumed; see brief section 7)."""

    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"
    NEEDS_VERIFICATION = "needs_verification"


class Classification(StrEnum):
    """What we can honestly say about a reported shortage given data quality."""

    CONFIRMED_SHORTAGE = "confirmed_shortage"
    ALERT_NEEDS_VERIFICATION = "alert_needs_verification"
    NO_SHORTAGE = "no_shortage"


class RootCause(StrEnum):
    DEMAND_SPIKE = "demand_spike"
    DELAYED_REPLENISHMENT = "delayed_replenishment"
    DISTRIBUTION_IMBALANCE = "distribution_imbalance"
    RECORD_ERROR = "record_error"
    UNKNOWN = "unknown"


class IssueCode(StrEnum):
    """Machine-readable reasons/data problems shared by evidence, eligibility and ground truth."""

    STALE_READING = "stale_reading"
    NEAR_EXPIRY = "near_expiry"
    QUARANTINED = "quarantined"
    COMMITTED_STOCK = "committed_stock"
    BELOW_PROTECTED_LEVEL = "below_protected_level"
    NO_STOCK = "no_stock"
    UNRECORDED_RECEIPT = "unrecorded_receipt"
    OVERDUE_ORDER = "overdue_order"
    INSUFFICIENT_CONSUMPTION_DATA = "insufficient_consumption_data"
    NO_STOCK_DATA = "no_stock_data"


class PlanOutcome(StrEnum):
    """What the planner concludes should happen next for a case."""

    TRANSFER_POSSIBLE = "transfer_possible"  # at least one option moves stock
    VERIFY_FIRST = "verify_first"  # the alert itself must be verified before acting
    ESCALATE = "escalate"  # no feasible source: escalate (FR-EXC-04)
    NO_ACTION = "no_action"  # no shortage on current evidence


class Role(StrEnum):
    """What a human may do in the case workflow (synthetic role set, D-032)."""

    FACILITY_INCHARGE = "facility_incharge"  # staff of the facility that reports the shortage
    CHC_MEDICAL_OFFICER = "chc_medical_officer"  # runs a CHC / district hospital
    STORE_MANAGER = "store_manager"  # runs the district warehouse
    DISTRICT_OFFICER = "district_officer"  # district-level authority
