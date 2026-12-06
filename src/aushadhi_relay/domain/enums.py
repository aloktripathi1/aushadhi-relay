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
