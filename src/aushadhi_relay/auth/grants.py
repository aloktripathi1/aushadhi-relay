"""The access allow-list (D-051): which verified Google email may sign in, and as what.

Only a district officer changes it. The first administrator comes from the deployer's
`BOOTSTRAP_ADMIN_EMAILS`, and can only ever become a district officer.
"""

from __future__ import annotations

import hashlib
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aushadhi_relay.auth.users import User
from aushadhi_relay.db.models import AccessGrantRow, FacilityRow
from aushadhi_relay.domain import Role

FACILITY_ROLES = frozenset({Role.FACILITY_INCHARGE, Role.CHC_MEDICAL_OFFICER, Role.STORE_MANAGER})


class GrantError(ValueError):
    """The change is not allowed; the message is safe to show the administrator."""


class Grant(BaseModel):
    id: str
    email: str
    name: str
    role: Role
    facility_id: str | None
    active: bool
    created_by: str
    updated_by: str
    updated_at: datetime
    last_login_at: datetime | None


def grant_id(email: str) -> str:
    return "g-" + hashlib.sha256(email.strip().lower().encode()).hexdigest()[:16]


def _view(row: AccessGrantRow) -> Grant:
    return Grant(
        id=row.id,
        email=row.email,
        name=row.name,
        role=Role(row.role),
        facility_id=row.facility_id,
        active=row.active,
        created_by=row.created_by,
        updated_by=row.updated_by,
        updated_at=row.updated_at,
        last_login_at=row.last_login_at,
    )


def as_user(grant: Grant | AccessGrantRow) -> User:
    return User(
        id=grant.id,
        name=grant.name,
        role=Role(grant.role),
        facility_id=grant.facility_id,
    )


class Grants:
    def __init__(self, session: Session) -> None:
        self._s = session

    # --- reads
    def by_id(self, grant_id_: str) -> AccessGrantRow | None:
        return self._s.get(AccessGrantRow, grant_id_)

    def active_user(self, grant_id_: str) -> User | None:
        row = self.by_id(grant_id_)
        return as_user(row) if row is not None and row.active else None

    def list(self) -> list[Grant]:
        rows = self._s.scalars(select(AccessGrantRow).order_by(AccessGrantRow.email))
        return [_view(r) for r in rows]

    # --- sign-in
    def sign_in(
        self, email: str, name: str, bootstrap: frozenset[str], now: datetime
    ) -> User | None:
        """The user this verified email may act as, or None (no grant, or switched off)."""
        email = email.strip().lower()
        row = self._s.scalar(select(AccessGrantRow).where(AccessGrantRow.email == email))
        if row is None and email in bootstrap:
            row = AccessGrantRow(
                id=grant_id(email),
                email=email,
                name=name,
                role=Role.DISTRICT_OFFICER.value,
                facility_id=None,
                active=True,
                created_by="bootstrap",
                created_at=now,
                updated_by="bootstrap",
                updated_at=now,
            )
            self._s.add(row)
        if row is None or not row.active:
            return None
        row.last_login_at = now
        self._s.flush()
        return as_user(row)

    # --- administration
    def _validate(self, role: Role, facility_id: str | None) -> str | None:
        if role in FACILITY_ROLES:
            if not facility_id:
                raise GrantError("this role belongs to a facility: choose one")
            if self._s.get(FacilityRow, facility_id) is None:
                raise GrantError(f"unknown facility {facility_id}")
            return facility_id
        return None  # a district officer is not tied to one facility

    def _active_officers(self, excluding: str | None = None) -> int:
        q = (
            select(func.count())
            .select_from(AccessGrantRow)
            .where(
                AccessGrantRow.role == Role.DISTRICT_OFFICER.value, AccessGrantRow.active.is_(True)
            )
        )
        if excluding:
            q = q.where(AccessGrantRow.id != excluding)
        return self._s.scalar(q) or 0

    def upsert(
        self,
        *,
        email: str,
        name: str,
        role: Role,
        facility_id: str | None,
        active: bool,
        by: str,
        now: datetime,
    ) -> Grant:
        email = email.strip().lower()
        if "@" not in email or len(email) > 320 or " " in email:
            raise GrantError("enter a valid email address")
        facility = self._validate(role, facility_id)
        row = self.by_id(grant_id(email))
        if row is None:
            row = AccessGrantRow(
                id=grant_id(email),
                email=email,
                created_by=by,
                created_at=now,
            )
            self._s.add(row)
        else:
            demotes = row.role == Role.DISTRICT_OFFICER.value and (
                role is not Role.DISTRICT_OFFICER or not active
            )
            if demotes and row.active and self._active_officers(excluding=row.id) == 0:
                raise GrantError("keep at least one active district officer")
        row.name = name.strip()[:200] or email.split("@")[0]
        row.role = role.value
        row.facility_id = facility
        row.active = active
        row.updated_by = by
        row.updated_at = now
        self._s.flush()
        return _view(row)

    def deactivate(self, grant_id_: str, *, by: str, now: datetime) -> Grant:
        row = self.by_id(grant_id_)
        if row is None:
            raise GrantError("no such person")
        return self.upsert(
            email=row.email,
            name=row.name,
            role=Role(row.role),
            facility_id=row.facility_id,
            active=False,
            by=by,
            now=now,
        )
