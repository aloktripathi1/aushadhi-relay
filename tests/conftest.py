"""Shared fixtures. DB tests run against a real PostgreSQL, built by the real migrations."""

from __future__ import annotations

import hashlib
import os
import random
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

# Under pytest-xdist every worker (gw0, gw1, ...) gets its own database, because the `engine`
# fixture rebuilds the schema from scratch and workers must not wipe each other's tables.
WORKER = os.environ.get("PYTEST_XDIST_WORKER", "")


def _for_worker(url: str) -> str:
    if not WORKER:
        return url
    parsed = make_url(url)
    return parsed.set(database=f"{parsed.database}_{WORKER}").render_as_string(hide_password=False)


TEST_DB_URL = _for_worker(
    os.environ.get(
        "TEST_DATABASE_URL", "postgresql+psycopg://relay:relay@localhost:5432/relay_test"
    )
)
ROOT = Path(__file__).resolve().parent.parent


def alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def fresh_seed() -> int:
    """A seed that is new on every run (the point of the hidden suites) and the same on every
    xdist worker of one run. `HIDDEN_SEED` pins it. Workers must collect identical test ids,
    so a seed drawn independently in each worker would break collection."""
    pinned = os.environ.get("HIDDEN_SEED")
    if pinned:
        return int(pinned)
    run_id = os.environ.get("PYTEST_XDIST_TESTRUNUID")  # one value shared by all workers
    if run_id:
        return int(hashlib.sha256(run_id.encode()).hexdigest(), 16) % (10**9 - 1) + 1
    return random.SystemRandom().randrange(1, 10**9)


def _create_worker_database() -> None:
    """Make this worker's database if it does not exist yet (needs the right to create one)."""
    url = make_url(TEST_DB_URL)
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": url.database}
            ).scalar()
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    finally:
        admin.dispose()


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    eng = create_engine(TEST_DB_URL)
    try:
        if WORKER:
            _create_worker_database()
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        if os.environ.get("REQUIRE_DB") == "1":
            raise  # CI must never silently skip database tests
        pytest.skip("PostgreSQL not reachable; run scripts/dev_postgres.sh start")
    # Start from an empty schema and apply the real migrations.
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    command.upgrade(alembic_config(TEST_DB_URL), "head")
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    """A session wrapped in an outer transaction that is rolled back after every test."""
    conn = engine.connect()
    outer = conn.begin()
    sess = Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
    try:
        yield sess
    finally:
        sess.close()
        outer.rollback()
        conn.close()


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Under xdist (`--dist loadgroup`) keep some tests together on one worker.

    The restore-script tests share one fixed scratch database name (`restore.sh`), and the
    simulator's fault census needs every seed in one process. Serial runs ignore the marks.
    """
    for item in items:
        if "pg" in getattr(item, "fixturenames", ()):
            item.add_marker(pytest.mark.xdist_group("pg-restore"))
        if item.path.name == "test_field_simulation.py":
            # The fault census counts what the seeds injected, in one process: keep them together.
            item.add_marker(pytest.mark.xdist_group("field-simulation"))
