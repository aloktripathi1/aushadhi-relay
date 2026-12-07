"""Helpers for reading stock snapshots."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from fractions import Fraction

from aushadhi_relay.domain import StockBatch


def latest_readings(
    batches: Iterable[StockBatch], *, known_at: datetime | None = None
) -> list[StockBatch]:
    """The newest reading of each batch, ignoring any reading after `known_at`."""
    best: dict[tuple[str, str, str], StockBatch] = {}
    for b in batches:
        if known_at is not None and b.provenance.as_of > known_at:
            continue
        key = (b.facility_id, b.medicine_id, b.batch_no)
        cur = best.get(key)
        if cur is None or b.provenance.as_of > cur.provenance.as_of:
            best[key] = b
    return sorted(best.values(), key=lambda b: (b.facility_id, b.medicine_id, b.batch_no))


def oldest_reading_age_days(batches: Iterable[StockBatch], now: datetime) -> float | None:
    """Age of the stalest batch reading: one old batch makes the whole count uncertain."""
    ages = [(now - b.provenance.as_of).total_seconds() / 86400 for b in batches]
    return max(ages) if ages else None


def floor_to_pack(qty: int, pack: int) -> int:
    return (max(qty, 0) // pack) * pack


def ceil_to_pack(qty: float | Fraction, pack: int) -> int:
    import math

    return max(0, math.ceil(qty / pack)) * pack
