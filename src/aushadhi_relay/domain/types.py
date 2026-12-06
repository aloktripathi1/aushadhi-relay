"""Shared value types: timezone-safe datetimes, bounded confidence, provenance."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from aushadhi_relay.domain.enums import ProvenanceKind


def _require_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware (naive datetimes are rejected)")
    return value.astimezone(UTC)


UtcDateTime = Annotated[datetime, AfterValidator(_require_aware_utc)]
"""A timezone-aware datetime, normalised to UTC. Naive datetimes are rejected."""

Confidence = Annotated[float, Field(ge=0.0, le=1.0)]
"""Our belief that a fact is accurate, from 0 (no trust) to 1 (certain)."""

Identifier = Annotated[str, StringConstraints(min_length=1, max_length=64, strip_whitespace=True)]
"""A non-empty opaque identifier such as `phc-007` or `med-paracetamol-500`."""

NonNegInt = Annotated[int, Field(ge=0)]
PosInt = Annotated[int, Field(gt=0)]


class DomainModel(BaseModel):
    """Base for all domain objects: immutable, and unknown fields are errors."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Provenance(DomainModel):
    """Where a fact came from, when it was true, and how much we trust it (D-005)."""

    source: Identifier
    kind: ProvenanceKind
    as_of: UtcDateTime
    confidence: Confidence

    def age(self, now: UtcDateTime) -> timedelta:
        """How old the fact is at `now`. `now` is always injected, never read from the clock."""
        return now - self.as_of
