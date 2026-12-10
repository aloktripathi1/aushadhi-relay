"""Observer that turns case events into Field Chat messages, inside the same transaction."""

from __future__ import annotations

from sqlalchemy.orm import Session

from aushadhi_relay.cases import Action, Case, CaseEvent
from aushadhi_relay.chat.builder import Directory, build_messages, build_reminders
from aushadhi_relay.db.case_store import CaseStore
from aushadhi_relay.db.chat_store import ChatStore
from aushadhi_relay.db.repository import InventoryRepository


def chat_observer(session: Session):  # type: ignore[no-untyped-def]
    store, cases, inventory = ChatStore(session), CaseStore(session), InventoryRepository(session)

    def on_event(case: Case, event: CaseEvent) -> None:
        overdue = event.action is Action.ANNOTATE and event.payload.get("kind") == "overdue"
        if event.action is Action.ANNOTATE and not overdue:
            return  # commentary must not supersede an open question or send anything
        if not overdue:
            store.supersede_open(case.case_id)  # a reminder leaves the open question answerable
        plan = next(
            (
                e.payload
                for e in reversed(cases.events(case.case_id))
                if e.action is Action.SUBMIT_PLAN
            ),
            None,
        )
        directory = Directory(
            facilities={f.id: f for f in inventory.list_facilities()},
            medicines={m.id: m for m in inventory.list_medicines()},
        )
        build = build_reminders if overdue else build_messages
        for message in build(case, event, plan, directory):
            store.add(message)

    return on_event
