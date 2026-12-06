"""Field Chat vocabulary: a message with structured quick-reply choices."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from aushadhi_relay.cases import Action, CaseState
from aushadhi_relay.domain import Role
from aushadhi_relay.domain.types import DomainModel, Identifier, UtcDateTime


class MessageStatus(StrEnum):
    OPEN = "open"  # waiting for a reply
    ANSWERED = "answered"
    SUPERSEDED = "superseded"  # the case moved on; replying is no longer possible
    INFO = "info"  # nothing to answer


class Choice(DomainModel):
    id: Identifier
    label_en: str
    label_hi: str
    action: Action
    reason_en: str = ""  # canned reason recorded on the case event
    needs_quantity: bool = False  # the reply must also carry a number (units received)
    payload: dict[str, Any] = Field(default_factory=dict)


class NewMessage(DomainModel):
    case_id: Identifier
    to_role: Role
    to_facility_id: Identifier | None
    template_id: Identifier
    text_en: str
    text_hi: str
    choices: tuple[Choice, ...] = ()
    state_at_send: CaseState
    created_at: UtcDateTime


class ChatMessage(NewMessage):
    id: int
    status: MessageStatus
    answered_by: str | None = None
    answered_at: datetime | None = None
    answer_choice: str | None = None
    answer_quantity: int | None = None
