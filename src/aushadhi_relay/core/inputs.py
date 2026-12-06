"""Everything the planner needs to know about one case, as plain immutable data.

The core never touches the database or the clock: callers assemble `CaseInputs` (from a
repository or from a synthetic world) and pass `now` in explicitly.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from aushadhi_relay.domain import (
    Commitment,
    ConsumptionRecord,
    Facility,
    FieldNote,
    Medicine,
    ProcurementRecord,
    StockBatch,
)


@dataclass(frozen=True)
class CaseInputs:
    now: datetime
    recipient: Facility
    medicine: Medicine
    facilities: Mapping[str, Facility]
    stock: Sequence[StockBatch]  # all readings for this medicine, every facility
    consumption: Sequence[ConsumptionRecord]  # this medicine, every facility
    commitments: Sequence[Commitment]
    procurement: Sequence[ProcurementRecord]
    notes: Sequence[FieldNote] = ()  # untrusted free text; only agents read it
