"""Is the database reachable, and is its schema the one this code expects? (for /readyz)"""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, text


def expected_revision(root: Path | None = None) -> str | None:
    """The newest migration shipped with this code, or None if the migration files are absent."""
    ini = (root or Path.cwd()) / "alembic.ini"
    if not ini.is_file():
        return None
    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str((root or Path.cwd()) / "migrations"))
    return ScriptDirectory.from_config(cfg).get_current_head()


def check_database(engine: Engine, root: Path | None = None) -> tuple[bool, dict[str, str]]:
    """(ready, details). Details are short words, never connection strings or error text."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            current = MigrationContext.configure(conn).get_current_revision()
    except Exception:
        return False, {"database": "unreachable"}
    wanted = expected_revision(root)
    if wanted is None:
        return True, {"database": "ok", "schema": "unchecked"}
    if current != wanted:
        return False, {"database": "ok", "schema": "out_of_date"}
    return True, {"database": "ok", "schema": "current"}
