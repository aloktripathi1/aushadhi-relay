from datetime import UTC, datetime, timedelta, timezone

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from aushadhi_relay.domain import Provenance, ProvenanceKind


def make(as_of: datetime, confidence: float = 0.9) -> Provenance:
    return Provenance(
        source="synthetic-generator",
        kind=ProvenanceKind.SYNTHETIC,
        as_of=as_of,
        confidence=confidence,
    )


def test_naive_datetime_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make(datetime(2026, 1, 1, 12, 0))


def test_offset_datetime_is_normalised_to_utc() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    p = make(datetime(2026, 1, 1, 12, 0, tzinfo=ist))
    assert p.as_of == datetime(2026, 1, 1, 6, 30, tzinfo=UTC)
    assert p.as_of.utcoffset() == timedelta(0)


def test_age_uses_injected_now() -> None:
    p = make(datetime(2026, 1, 1, tzinfo=UTC))
    assert p.age(datetime(2026, 1, 3, tzinfo=UTC)) == timedelta(days=2)


@given(st.floats(min_value=0.0, max_value=1.0))
def test_confidence_in_range_accepted(c: float) -> None:
    assert make(datetime(2026, 1, 1, tzinfo=UTC), c).confidence == c


@given(
    st.one_of(
        st.floats(min_value=1.0001, max_value=1e6), st.floats(max_value=-0.0001, min_value=-1e6)
    )
)
def test_confidence_out_of_range_rejected(c: float) -> None:
    with pytest.raises(ValidationError):
        make(datetime(2026, 1, 1, tzinfo=UTC), c)


@given(st.datetimes(timezones=st.timezones()))
def test_any_aware_datetime_becomes_utc_and_same_instant(dt: datetime) -> None:
    p = make(dt)
    assert p.as_of.utcoffset() == timedelta(0)
    # Compare instants via timestamp(), not ==: Python's == across *different* timezones returns
    # False for datetimes in an ambiguous/skipped DST hour (PEP 495). Hypothesis found one.
    assert p.as_of.timestamp() == dt.timestamp()


def test_models_are_immutable_and_forbid_extra_fields() -> None:
    p = make(datetime(2026, 1, 1, tzinfo=UTC))
    with pytest.raises(ValidationError):
        p.confidence = 0.1  # type: ignore[misc]
    with pytest.raises(ValidationError):
        Provenance(
            source="x",
            kind=ProvenanceKind.SYNTHETIC,
            as_of=datetime(2026, 1, 1, tzinfo=UTC),
            confidence=0.5,
            surprise="boom",
        )  # type: ignore[call-arg]
