"""The schema must (a) match the models and (b) enforce rules even if Python code is bypassed."""

from __future__ import annotations

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aushadhi_relay.db.models import Base


def test_migrations_match_models(engine: Engine) -> None:
    """If someone edits models.py but forgets a migration, this fails."""
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], f"models and migrations have drifted: {diff}"


def _exec(session: Session, sql: str, **params: object) -> None:
    with session.begin_nested():
        session.execute(text(sql), params)


def _seed(session: Session) -> None:
    _exec(session, "INSERT INTO facility(id,name,type,district) VALUES ('f1','F1','phc','d1')")
    _exec(
        session,
        "INSERT INTO medicine(id,name,form,strength,pack_size,criticality,edl_tiers)"
        " VALUES ('m1','Med','tablet','500 mg',10,'standard','[]')",
    )


STOCK = (
    "INSERT INTO stock_snapshot(facility_id,medicine_id,batch_no,prov_as_of,quantity,expiry,"
    "status,prov_source,prov_kind,prov_confidence) VALUES "
    "('f1','m1','B1',now(),:q,'2027-01-01','available','s','synthetic',:c)"
)


@pytest.mark.parametrize(
    ("q", "c"), [(-1, 0.5), (10, 1.5), (10, -0.1)], ids=["negative-qty", "conf>1", "conf<0"]
)
def test_db_rejects_bad_stock_even_without_python_validation(
    session: Session, q: int, c: float
) -> None:
    _seed(session)
    with pytest.raises(IntegrityError):
        _exec(session, STOCK, q=q, c=c)


def test_db_rejects_unknown_enum_value(session: Session) -> None:
    with pytest.raises(IntegrityError):
        _exec(
            session, "INSERT INTO facility(id,name,type,district) VALUES ('x','X','spaceship','d')"
        )


def test_db_rejects_orphan_foreign_key(session: Session) -> None:
    with pytest.raises(IntegrityError):
        _exec(session, STOCK, q=5, c=0.5)  # facility f1 / medicine m1 do not exist


def test_db_rejects_self_parent_and_half_coordinates(session: Session) -> None:
    with pytest.raises(IntegrityError):
        _exec(
            session,
            "INSERT INTO facility(id,name,type,district,parent_id) VALUES ('a','A','phc','d','a')",
        )
    with pytest.raises(IntegrityError):
        _exec(
            session,
            "INSERT INTO facility(id,name,type,district,latitude) VALUES ('b','B','phc','d',10)",
        )


def test_db_rejects_consumption_with_reversed_period(session: Session) -> None:
    _seed(session)
    with pytest.raises(IntegrityError):
        _exec(
            session,
            "INSERT INTO consumption(facility_id,medicine_id,period_start,period_end,quantity,"
            "prov_source,prov_kind,prov_as_of,prov_confidence) VALUES "
            "('f1','m1','2026-02-02','2026-02-01',5,'s','synthetic',now(),0.5)",
        )
