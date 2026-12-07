"""Estimate average daily use over a trailing window, and say how complete the data is."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from fractions import Fraction

from aushadhi_relay.domain import ConsumptionRecord


@dataclass(frozen=True)
class UseEstimate:
    exact: Fraction  # units per day, exactly: thresholds are compared on this, never on a float
    window_days: int
    covered_days: int  # days of the window actually backed by records
    newest_as_of: datetime

    @property
    def avg_daily(self) -> float:
        """For display and ratios only. Do not compare it with a threshold or round it up."""
        return float(self.exact)

    @property
    def complete(self) -> bool:
        return self.covered_days >= self.window_days


def estimate_daily_use(
    records: Iterable[ConsumptionRecord], *, now: datetime, window_days: int
) -> UseEstimate | None:
    """Average units/day over the `window_days` days that end yesterday (relative to `now`).

    Records are pro-rated by day overlap, and the average divides by the days actually covered,
    so missing history does not silently deflate demand. Returns None if nothing overlaps.
    `now` is injected: this function never reads the clock.
    """
    end = now.date() - timedelta(days=1)
    start = end - timedelta(days=window_days - 1)
    total = Fraction(0)
    covered = 0
    newest: datetime | None = None
    for r in records:
        lo, hi = max(start, r.period_start), min(end, r.period_end)
        if hi < lo:
            continue
        days = (hi - lo).days + 1
        total += Fraction(r.quantity * days, r.days)
        covered += days
        newest = r.provenance.as_of if newest is None else max(newest, r.provenance.as_of)
    if covered == 0 or newest is None:
        return None
    return UseEstimate(total / covered, window_days, min(covered, window_days), newest)
