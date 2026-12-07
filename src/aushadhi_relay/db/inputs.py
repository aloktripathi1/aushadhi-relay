"""Assemble `CaseInputs` for the deterministic core from the database."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.db.repository import InventoryRepository


class UnknownReference(LookupError):
    """The facility or the medicine does not exist (a client mistake, not a server fault)."""


def load_case_inputs(
    session: Session, recipient_id: str, medicine_id: str, now: datetime
) -> CaseInputs:
    repo = InventoryRepository(session)
    recipient = repo.get_facility(recipient_id)
    medicine = repo.get_medicine(medicine_id)
    if recipient is None or medicine is None:
        raise UnknownReference(f"unknown facility {recipient_id!r} or medicine {medicine_id!r}")
    return CaseInputs(
        now=now,
        recipient=recipient,
        medicine=medicine,
        facilities={f.id: f for f in repo.list_facilities()},
        stock=repo.current_stock(medicine_id=medicine_id, known_at=now),
        consumption=repo.medicine_consumption(medicine_id),
        commitments=repo.medicine_commitments(medicine_id),
        procurement=repo.medicine_procurement(medicine_id),
        notes=repo.medicine_notes(medicine_id),
    )
