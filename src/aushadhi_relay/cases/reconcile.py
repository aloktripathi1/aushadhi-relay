"""Compare what was planned, what the source says it sent and what the recipient says arrived.

Pure and deterministic. It compares human-reported documents; it cannot know physical truth, and
the result says so only by being a record of disagreement, never a verdict on who is right.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

UNSPECIFIED = "unspecified"  # a recipient who gave only a total (quick reply) names no batch


class Status(StrEnum):
    MATCHED = "matched"
    SHORT = "short"  # less arrived than the plan asked for
    OVER = "over"  # more arrived than the plan asked for
    BATCH_MISMATCH = "batch_mismatch"  # the total is right, the batches are not


@dataclass(frozen=True)
class Discrepancy:
    kind: str  # short | over | unplanned_batch | missing_batch | dispatch_differs
    batch_no: str
    planned: int
    dispatched: int
    received: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "batch_no": self.batch_no,
            "planned": self.planned,
            "dispatched": self.dispatched,
            "received": self.received,
        }


@dataclass(frozen=True)
class Reconciliation:
    status: Status
    planned_qty: int
    dispatched_qty: int
    received_qty: int
    discrepancies: tuple[Discrepancy, ...]

    def as_payload(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "planned_qty": self.planned_qty,
            "dispatched_qty": self.dispatched_qty,
            "received_qty": self.received_qty,
            "discrepancies": [d.as_dict() for d in self.discrepancies],
        }


def _by_batch(lines: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for ln in lines:
        out[str(ln.get("batch_no", UNSPECIFIED))] += int(ln["quantity"])
    return dict(out)


def reconcile(
    planned: Sequence[Mapping[str, Any]],
    dispatched: Sequence[Mapping[str, Any]],
    received: Sequence[Mapping[str, Any]],
) -> Reconciliation:
    p, d, r = _by_batch(planned), _by_batch(dispatched), _by_batch(received)
    plan_total, sent_total, got_total = sum(p.values()), sum(d.values()), sum(r.values())
    found: list[Discrepancy] = []

    if UNSPECIFIED in r:
        # Only a total was reported: compare totals, say nothing about batches.
        batches: list[str] = []
    else:
        batches = sorted(set(p) | set(d) | set(r))
    for b in batches:
        pq, dq, rq = p.get(b, 0), d.get(b, 0), r.get(b, 0)
        if pq == dq == rq:
            continue
        if pq == 0 and (dq or rq):
            kind = "unplanned_batch"
        elif rq == 0 and (pq or dq):
            kind = "missing_batch"
        elif rq < min(pq, dq if d else pq):
            kind = "short"
        elif rq > max(pq, dq):
            kind = "over"
        else:
            kind = "dispatch_differs"
        found.append(Discrepancy(kind, b, pq, dq, rq))

    if got_total < plan_total:
        status = Status.SHORT
    elif got_total > plan_total:
        status = Status.OVER
    elif found:
        status = Status.BATCH_MISMATCH
    else:
        status = Status.MATCHED
    return Reconciliation(status, plan_total, sent_total, got_total, tuple(found))
