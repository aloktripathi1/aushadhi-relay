from __future__ import annotations

from datetime import datetime

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from aushadhi_relay.chat.model import ChatMessage, Choice, MessageStatus, NewMessage
from aushadhi_relay.db.models import ChatMessageRow
from aushadhi_relay.domain import Role


class MessageNotFound(KeyError):
    pass


def _to_domain(r: ChatMessageRow) -> ChatMessage:
    return ChatMessage(
        id=r.id,
        case_id=r.case_id,
        to_role=r.to_role,
        to_facility_id=r.to_facility_id,
        template_id=r.template_id,
        text_en=r.text_en,
        text_hi=r.text_hi,
        choices=tuple(Choice.model_validate(c) for c in r.choices),
        state_at_send=r.state_at_send,
        created_at=r.created_at,
        status=r.status,
        answered_by=r.answered_by,
        answered_at=r.answered_at,
        answer_choice=r.answer_choice,
        answer_quantity=r.answer_quantity,
    )


class ChatStore:
    def __init__(self, session: Session) -> None:
        self._s = session

    def add(self, m: NewMessage) -> ChatMessage:
        row = ChatMessageRow(
            case_id=m.case_id,
            to_role=m.to_role,
            to_facility_id=m.to_facility_id,
            template_id=m.template_id,
            text_en=m.text_en,
            text_hi=m.text_hi,
            choices=[c.model_dump(mode="json") for c in m.choices],
            state_at_send=m.state_at_send,
            status=MessageStatus.OPEN if m.choices else MessageStatus.INFO,
            created_at=m.created_at,
        )
        self._s.add(row)
        self._s.flush()
        return _to_domain(row)

    def get(self, message_id: int) -> ChatMessage:
        row = self._s.get(ChatMessageRow, message_id)
        if row is None:
            raise MessageNotFound(message_id)
        return _to_domain(row)

    def supersede_open(self, case_id: str) -> None:
        """The case moved on: questions asked earlier can no longer be answered."""
        self._s.execute(
            update(ChatMessageRow)
            .where(ChatMessageRow.case_id == case_id, ChatMessageRow.status == MessageStatus.OPEN)
            .values(status=MessageStatus.SUPERSEDED)
        )

    def mark_answered(
        self, message_id: int, by: str, at: datetime, choice: str, quantity: int | None
    ) -> None:
        self._s.execute(
            update(ChatMessageRow)
            .where(ChatMessageRow.id == message_id, ChatMessageRow.status == MessageStatus.OPEN)
            .values(
                status=MessageStatus.ANSWERED,
                answered_by=by,
                answered_at=at,
                answer_choice=choice,
                answer_quantity=quantity,
            )
        )

    def for_user(self, role: Role, facility_id: str | None) -> list[ChatMessage]:
        """Messages addressed to this role at this facility. The district officer sees all."""
        q = select(ChatMessageRow).order_by(ChatMessageRow.created_at, ChatMessageRow.id)
        if role is not Role.DISTRICT_OFFICER:
            q = q.where(
                ChatMessageRow.to_role == role,
                or_(
                    ChatMessageRow.to_facility_id.is_(None),
                    ChatMessageRow.to_facility_id == facility_id,
                ),
            )
        return [_to_domain(r) for r in self._s.scalars(q)]
