"""Load a synthetic world into the database."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from aushadhi_relay.db.repository import InventoryRepository
from aushadhi_relay.synth.world import World

_TABLES = (
    "case_event, shortage_case, stock_snapshot, consumption, commitment, "
    "procurement_order, field_note, medicine, facility"
)


def reset_tables(session: Session) -> None:
    """Delete all inventory data. Only ever used on development/test databases."""
    session.execute(text(f"TRUNCATE {_TABLES} RESTART IDENTITY CASCADE"))


def seed_world(session: Session, world: World) -> None:
    """Insert every record of `world`. Parents are inserted before children (FK order)."""
    repo = InventoryRepository(session)
    repo.add_facilities(world.facilities)
    repo.add_medicines(world.medicines)
    repo.add_stock(world.stock)
    repo.add_consumption(world.consumption)
    repo.add_commitments(world.commitments)
    repo.add_procurement(world.procurement)
    repo.add_notes(world.notes)
