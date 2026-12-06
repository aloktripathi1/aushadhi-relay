"""Distance and a simple delivery-time estimate."""

from __future__ import annotations

import math

from aushadhi_relay.domain import Facility
from aushadhi_relay.policy import Policy

_EARTH_KM = 6371.0088


def distance_km(a: Facility, b: Facility) -> float | None:
    """Great-circle distance, or None if either facility lacks coordinates."""
    if a.latitude is None or a.longitude is None or b.latitude is None or b.longitude is None:
        return None
    p1, p2 = math.radians(a.latitude), math.radians(b.latitude)
    dphi = p2 - p1
    dlmb = math.radians(b.longitude - a.longitude)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * _EARTH_KM * math.asin(math.sqrt(h))


def transit_hours(km: float, policy: Policy) -> float:
    """Straight-line distance at an assumed average speed, plus fixed handling time."""
    return km / policy.transport_speed_kmh + policy.handling_hours
