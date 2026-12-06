from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aushadhi_relay.db.models import LlmCallRow
from aushadhi_relay.llm.govern import CallRecord


class DbCallLog:
    """Postgres-backed call log and spend ledger (shared by every process and session)."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def record(self, entry: CallRecord) -> None:
        self._s.add(LlmCallRow(**entry.model_dump()))
        self._s.flush()

    def live_spend_usd(self) -> float:
        total = self._s.scalar(
            select(func.coalesce(func.sum(LlmCallRow.cost_usd), 0.0)).where(
                LlmCallRow.cached.is_(False)
            )
        )
        return float(total or 0.0)
