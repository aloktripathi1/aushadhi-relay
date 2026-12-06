"""Persistence for cases: append events, keep the projection in step, never overwrite history."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from aushadhi_relay.cases import Actor, Case, CaseEvent, CaseState, replay
from aushadhi_relay.cases.model import TERMINAL_STATES
from aushadhi_relay.db.models import CaseEventRow, ShortageCaseRow


class ConcurrentUpdate(Exception):
    """Another writer advanced the case first; reload and retry."""


class CaseNotFound(KeyError):
    pass


def _event_to_row(e: CaseEvent) -> CaseEventRow:
    return CaseEventRow(
        case_id=e.case_id,
        seq=e.seq,
        action=e.action,
        actor_kind=e.actor.kind,
        actor_id=e.actor.id,
        actor_role=e.actor.role,
        actor_facility_id=e.actor.facility_id,
        from_state=e.from_state,
        to_state=e.to_state,
        at=e.at,
        reason=e.reason,
        payload=e.payload,
        evidence_refs=list(e.evidence_refs),
        rule_version=e.rule_version,
    )


def _row_to_event(r: CaseEventRow) -> CaseEvent:
    return CaseEvent(
        case_id=r.case_id,
        seq=r.seq,
        action=r.action,
        actor=Actor(
            kind=r.actor_kind, id=r.actor_id, role=r.actor_role, facility_id=r.actor_facility_id
        ),
        from_state=r.from_state,
        to_state=r.to_state,
        at=r.at,
        reason=r.reason,
        payload=dict(r.payload),
        evidence_refs=tuple(r.evidence_refs),
        rule_version=r.rule_version,
    )


class CaseStore:
    def __init__(self, session: Session) -> None:
        self._s = session

    def create(self, case: Case, first_event: CaseEvent) -> None:
        self._s.add(self._projection(case))
        self._s.flush()  # the event's FK needs the case row first
        self._s.add(_event_to_row(first_event))
        self._s.flush()

    def append(self, before: Case, event: CaseEvent, after: Case) -> None:
        """Atomically add `event` and advance the projection, only if nobody else did first."""
        self._s.add(_event_to_row(event))
        self._s.flush()  # a concurrent writer of the same seq fails here on the primary key
        result = self._s.execute(
            update(ShortageCaseRow)
            .where(ShortageCaseRow.id == before.case_id, ShortageCaseRow.seq == before.seq)
            .values(
                state=after.state,
                seq=after.seq,
                urgency=after.urgency,
                updated_at=after.updated_at,
                snapshot=after.model_dump(mode="json"),
            )
        )
        if result.rowcount != 1:  # type: ignore[attr-defined]
            raise ConcurrentUpdate(before.case_id)

    # ------------------------------------------------------------------ reads
    def get(self, case_id: str) -> Case:
        row = self._s.get(ShortageCaseRow, case_id)
        if row is None:
            raise CaseNotFound(case_id)
        return Case.model_validate(row.snapshot)

    def events(self, case_id: str) -> list[CaseEvent]:
        rows = self._s.scalars(
            select(CaseEventRow).where(CaseEventRow.case_id == case_id).order_by(CaseEventRow.seq)
        )
        return [_row_to_event(r) for r in rows]

    def list_cases(
        self, states: Sequence[CaseState] | None = None, *, live_only: bool = False
    ) -> list[Case]:
        q = select(ShortageCaseRow).order_by(ShortageCaseRow.opened_at, ShortageCaseRow.id)
        if states:
            q = q.where(ShortageCaseRow.state.in_(list(states)))
        if live_only:
            q = q.where(ShortageCaseRow.state.not_in(list(TERMINAL_STATES)))
        return [Case.model_validate(r.snapshot) for r in self._s.scalars(q)]

    def live_case_for(self, recipient_id: str, medicine_id: str) -> Case | None:
        q = select(ShortageCaseRow).where(
            ShortageCaseRow.recipient_id == recipient_id,
            ShortageCaseRow.medicine_id == medicine_id,
            ShortageCaseRow.state.not_in(list(TERMINAL_STATES)),
        )
        row = self._s.scalars(q).first()
        return Case.model_validate(row.snapshot) if row else None

    def projection_matches_history(self, case_id: str) -> bool:
        """True if the cached projection equals a replay of the events (a consistency audit)."""
        return replay(self.events(case_id)) == self.get(case_id)

    @staticmethod
    def _projection(case: Case) -> ShortageCaseRow:
        return ShortageCaseRow(
            id=case.case_id,
            recipient_id=case.recipient_id,
            medicine_id=case.medicine_id,
            state=case.state,
            urgency=case.urgency,
            seq=case.seq,
            need_qty=case.need_qty,
            opened_at=case.opened_at,
            updated_at=case.updated_at,
            snapshot=case.model_dump(mode="json"),
        )
