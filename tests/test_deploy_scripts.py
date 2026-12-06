"""The host-side deploy scripts (D-045, D-046), run for real against a local PostgreSQL.

`aws` is replaced by a stub and uploads by a directory copy; everything else is the production
code path: the same shell, the same `pg_dump`, `pg_restore` and `psql`.
"""

from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, text

from conftest import TEST_DB_URL

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "deploy" / "scripts"

needs_pg_tools = pytest.mark.skipif(
    not (shutil.which("pg_dump") and shutil.which("pg_restore") and shutil.which("psql")),
    reason="PostgreSQL client tools not installed",
)
SECRET_VALUE = "s3cr3t-value-that-must-never-be-logged"
GOOD_PW = "a" * 24


def param(path: str, value: str) -> dict[str, str]:
    return {"Name": f"/aushadhi/prod/{path}", "Value": value, "Type": "SecureString"}


GOOD = [
    param("app/SECRET_KEY", SECRET_VALUE + "-" + "k" * 30),
    param("app/DEMO_MODE", "true"),
    param("app/LLM_MODE", "replay"),
    param("db/POSTGRES_PASSWORD", GOOD_PW),
    param("edge/SITE_ADDRESS", "1-2-3-4.sslip.io"),
    param("edge/ACME_EMAIL", "ops@example.org"),
]


@pytest.fixture
def box(tmp_path: Path) -> dict[str, str]:
    """An isolated 'host': data and secrets dirs, an aws stub that records its calls."""
    stub = tmp_path / "aws"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        'echo "$*" >>"$STUB_LOG"\n'
        'case "$*" in\n'
        '  *"ssm get-parameters-by-path"*) cat "$STUB_PARAMS" ;;\n'
        "  *) exit 0 ;;\n"
        "esac\n"
    )
    stub.chmod(0o755)
    (tmp_path / "params.json").write_text(json.dumps({"Parameters": GOOD}))
    env = {
        **os.environ,
        "HOST_ENV": str(tmp_path / "no-such-host.env"),
        "DATA_DIR": str(tmp_path / "data"),
        "SECRETS_DIR": str(tmp_path / "run"),
        "AWS_CMD": str(stub),
        "STUB_LOG": str(tmp_path / "aws.log"),
        "STUB_PARAMS": str(tmp_path / "params.json"),
        "METRICS": "on",
        "BACKUP_BUCKET": "test-bucket",
        "IMAGE_REPO": "ghcr.io/example/app",
    }
    (tmp_path / "data").mkdir()
    return env


def run(
    script: str, *args: str, env: dict[str, str], stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPTS / script), *args],
        env=env, input=stdin, capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip


def render(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", f'. "{SCRIPTS}/render-env.sh"; render_env'],
        env=env, capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip


def set_params(env: dict[str, str], params: list[dict[str, str]]) -> None:
    Path(env["STUB_PARAMS"]).write_text(json.dumps({"Parameters": params}))


# ------------------------------------------------ shellcheck
@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck not installed")
def test_every_script_passes_shellcheck() -> None:
    scripts = sorted(str(p) for p in SCRIPTS.glob("*.sh"))
    assert scripts
    r = subprocess.run(
        ["shellcheck", "-x", "-P", "SCRIPTDIR", *scripts],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr


# ------------------------------------------------ render-env
def test_secrets_are_rendered_per_container_group_with_tight_permissions(
    box: dict[str, str],
) -> None:
    r = render(box)
    assert r.returncode == 0, r.stderr
    run_dir = Path(box["SECRETS_DIR"])
    assert (run_dir.stat().st_mode & 0o777) == 0o700
    app, db, caddy = ((run_dir / f).read_text() for f in ("app.env", "db.env", "caddy.env"))
    for f in ("app.env", "db.env", "caddy.env"):
        assert ((run_dir / f).stat().st_mode & 0o777) == 0o600
    assert "SECRET_KEY=" in app and "DEMO_MODE=true" in app
    assert f"DATABASE_URL=postgresql+psycopg://relay:{GOOD_PW}@db:5432/relay" in app
    assert db == f"POSTGRES_PASSWORD={GOOD_PW}\n"  # the database sees nothing else
    assert caddy == "SITE_ADDRESS=1-2-3-4.sslip.io\nACME_EMAIL=ops@example.org\n"
    assert "SECRET_KEY" not in db + caddy
    assert (
        Path(box["DATA_DIR"]) / "deploy" / "site_address"
    ).read_text().strip() == "1-2-3-4.sslip.io"
    assert SECRET_VALUE not in r.stdout + r.stderr  # secret values are never printed
    assert not any(p.name.startswith(".render") for p in run_dir.iterdir())  # no temp leftovers


def test_unknown_and_misplaced_parameters_are_ignored_by_name_only(box: dict[str, str]) -> None:
    extra = [param("app/PATH", "/evil"), param("db/SECRET_KEY", "x"), param("weird/NAME", "v")]
    extra += [param("toplevel", "v"), param("app/deep/er", "v")]
    set_params(box, [*GOOD, *extra])
    r = render(box)
    assert r.returncode == 0, r.stderr
    assert "ignoring unknown parameter app/PATH" in r.stderr
    app = (Path(box["SECRETS_DIR"]) / "app.env").read_text()
    assert "PATH=" not in app and "evil" not in app
    assert "SECRET_KEY" not in (Path(box["SECRETS_DIR"]) / "db.env").read_text()


@pytest.mark.parametrize(
    "missing", ["app/SECRET_KEY", "db/POSTGRES_PASSWORD", "edge/SITE_ADDRESS", "edge/ACME_EMAIL"]
)
def test_a_missing_required_parameter_stops_the_deploy(box: dict[str, str], missing: str) -> None:
    set_params(box, [p for p in GOOD if not p["Name"].endswith(missing)])
    r = render(box)
    assert r.returncode != 0 and missing.split("/")[1] in r.stderr
    assert not (Path(box["SECRETS_DIR"]) / "app.env").exists()  # nothing half-written


def test_a_failed_render_leaves_the_previous_files_untouched(box: dict[str, str]) -> None:
    assert render(box).returncode == 0
    before = (Path(box["SECRETS_DIR"]) / "app.env").read_text()
    set_params(box, [p for p in GOOD if "SECRET_KEY" not in p["Name"]])
    assert render(box).returncode != 0
    assert (Path(box["SECRETS_DIR"]) / "app.env").read_text() == before


@pytest.mark.parametrize("bad", ["line1\nline2", "a\rb", ""])
def test_values_with_line_breaks_or_empty_are_refused(box: dict[str, str], bad: str) -> None:
    set_params(box, [*GOOD, param("app/DEMO_PASSWORD", bad)])
    r = render(box)
    assert r.returncode != 0 and "DEMO_PASSWORD" in r.stderr


@pytest.mark.parametrize(
    "pw", ["short", "has space and is long enough", "p@ss/word:with#chars-123456"]
)
def test_the_database_password_must_be_url_safe_and_long(box: dict[str, str], pw: str) -> None:
    set_params(
        box, [p for p in GOOD if "POSTGRES" not in p["Name"]] + [param("db/POSTGRES_PASSWORD", pw)]
    )
    r = render(box)
    assert r.returncode != 0 and "POSTGRES_PASSWORD" in r.stderr


def test_a_failing_ssm_call_is_fatal(box: dict[str, str]) -> None:
    box["AWS_CMD"] = "false"
    r = render(box)
    assert r.returncode != 0 and "could not read parameters" in r.stderr


# ------------------------------------------------ apply.sh guards (no Docker needed)
DIGEST = "sha256:" + "a" * 64


@pytest.mark.parametrize(
    ("image", "message"),
    [
        ("ghcr.io/example/app:latest", "image must come from"),
        ("ghcr.io/example/app", "image must come from"),
        ("ghcr.io/other/app@" + DIGEST, "image must come from"),
        ("ghcr.io/example/app@sha256:abc", "pinned by digest"),
        ("ghcr.io/example/app@sha256:" + "G" * 64, "pinned by digest"),
        ("ghcr.io/example/app@sha256:" + "a" * 63, "pinned by digest"),
    ],
)
def test_only_our_own_images_pinned_by_digest_can_be_deployed(
    box: dict[str, str], image: str, message: str
) -> None:
    r = run("apply.sh", image, env=box)
    assert r.returncode != 0 and message in r.stderr


def test_a_malformed_digest_is_refused_even_for_our_repo(box: dict[str, str]) -> None:
    r = run("apply.sh", "ghcr.io/example/app@sha256:" + "A" * 64, env=box)
    assert r.returncode != 0 and "pinned by digest" in r.stderr


def test_reconcile_needs_an_existing_release(box: dict[str, str]) -> None:
    r = run("apply.sh", "--reconcile", env=box)
    assert r.returncode != 0 and "nothing has been deployed" in r.stderr


def test_apply_needs_an_argument_and_a_configured_repo(box: dict[str, str]) -> None:
    assert "usage" in run("apply.sh", env=box).stderr
    assert (
        run("apply.sh", "x", env={k: v for k, v in box.items() if k != "IMAGE_REPO"}).returncode
        != 0
    )


def test_two_deploys_cannot_run_at_once(box: dict[str, str]) -> None:
    deploy = Path(box["DATA_DIR"]) / "deploy"
    deploy.mkdir()
    holder = subprocess.Popen(["flock", str(deploy / "lock"), "sleep", "20"])
    try:
        import time

        time.sleep(0.5)
        r = run("apply.sh", "--reconcile", env=box)
        assert r.returncode != 0 and "another deploy is running" in r.stderr
    finally:
        holder.kill()


# ------------------------------------------------ backup and restore against a real PostgreSQL
@pytest.fixture
def pg(engine: Engine, box: dict[str, str], tmp_path: Path) -> Iterator[dict[str, str]]:
    url = create_engine(TEST_DB_URL).url
    env = {
        **box,
        "PGHOST": url.host or "localhost",
        "PGPORT": str(url.port or 5432),
        "PGUSER": url.username or "relay",
        "PGPASSWORD": url.password or "relay",
        "PG_USER": url.username or "relay",
        "DB_EXEC": "",
        "METRICS": "off",
        "UPLOAD_DIR": str(tmp_path / "bucket"),
        "DUMP_CMD": f"pg_dump -d {url.database} --format=custom --no-owner",
        "VERIFY_CMD": "pg_restore --list",
        "UPLOAD_CMD": 'mkdir -p "$UPLOAD_DIR/$(dirname "$key")" && cp "$file" "$UPLOAD_DIR/$key"',
        "FETCH_CMD": 'cp "$UPLOAD_DIR/$src" "$file"',
        "APP_STOP": "true",
        "APP_START": "true",
    }
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("DROP DATABASE IF EXISTS relay_restore_check"))
    yield env
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("DROP DATABASE IF EXISTS relay_restore_check"))
        conn.execute(text("DROP DATABASE IF EXISTS relay_live_test WITH (FORCE)"))


def uploaded(env: dict[str, str]) -> list[Path]:
    return sorted(Path(env["UPLOAD_DIR"]).rglob("*.dump"))


@needs_pg_tools
def test_backup_dumps_verifies_uploads_and_stamps(pg: dict[str, str]) -> None:
    r = run("backup.sh", "daily", env=pg)
    assert r.returncode == 0, r.stderr
    [dump] = [p for p in uploaded(pg) if "/daily/" in str(p)]
    assert dump.name.startswith("relay-") and dump.stat().st_size > 8192
    assert (Path(pg["DATA_DIR"]) / "last_backup_ok").read_text().strip().isdigit()
    assert not list((Path(pg["DATA_DIR"]) / "backup").glob("dump.*"))  # temp file removed


@needs_pg_tools
def test_backup_publishes_success_and_failure_metrics(pg: dict[str, str]) -> None:
    pg["METRICS"] = "on"
    assert run("backup.sh", env=pg).returncode == 0
    assert "BackupSuccess,Value=1" in Path(pg["STUB_LOG"]).read_text()
    pg["DUMP_CMD"] = "false"
    assert run("backup.sh", env=pg).returncode != 0
    assert "BackupSuccess,Value=0" in Path(pg["STUB_LOG"]).read_text()


@needs_pg_tools
@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"DUMP_CMD": "echo tiny"}, "refusing to keep it"),
        ({"DUMP_CMD": "false"}, "pg_dump failed"),
        ({"VERIFY_CMD": "false"}, "cannot be read back"),
        ({"UPLOAD_CMD": "false"}, "upload failed"),
    ],
)
def test_a_bad_backup_is_refused_and_never_counts_as_fresh(
    pg: dict[str, str], override: dict[str, str], message: str
) -> None:
    r = run("backup.sh", env={**pg, **override})
    assert r.returncode != 0 and message in r.stderr
    assert not (Path(pg["DATA_DIR"]) / "last_backup_ok").exists()


def test_backup_kind_is_validated(box: dict[str, str]) -> None:
    assert "unknown backup kind" in run("backup.sh", "../../etc", env=box).stderr


@needs_pg_tools
def test_restore_proves_a_backup_without_touching_the_live_database(
    pg: dict[str, str], engine: Engine
) -> None:
    assert run("backup.sh", env=pg).returncode == 0
    [dump] = uploaded(pg)
    key = str(dump.relative_to(pg["UPLOAD_DIR"]))
    r = run("restore.sh", key, env=pg)
    assert r.returncode == 0, r.stderr
    assert "schema revision: 0007" in r.stderr and "rows in case_event" in r.stderr
    assert "proof only" in r.stderr
    with engine.connect() as conn:  # the scratch database is gone again
        assert (
            conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname='relay_restore_check'")
            ).first()
            is None
        )


@needs_pg_tools
def test_restore_accepts_a_local_file_and_rejects_nonsense(pg: dict[str, str]) -> None:
    assert run("backup.sh", env=pg).returncode == 0
    [dump] = uploaded(pg)
    assert run("restore.sh", str(dump), env=pg).returncode == 0
    assert "not a backup key" in run("restore.sh", "db/daily/../../etc/passwd", env=pg).stderr
    junk = Path(pg["DATA_DIR"]) / "junk.dump"
    junk.write_bytes(b"this is not a dump" * 100)
    r = run("restore.sh", str(junk), env=pg)
    assert r.returncode != 0 and "does not restore cleanly" in r.stderr
    assert "unknown option" in run("restore.sh", str(dump), "--oops", env=pg).stderr
    assert "usage" in run("restore.sh", env=pg).stderr
    empty = Path(pg["DATA_DIR"]) / "empty.dump"
    empty.write_bytes(b"")
    assert "empty" in run("restore.sh", str(empty), env=pg).stderr


@needs_pg_tools
def test_replacing_the_live_database_restores_its_contents_after_a_safety_backup(
    pg: dict[str, str], engine: Engine
) -> None:
    url = create_engine(TEST_DB_URL).url
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("DROP DATABASE IF EXISTS relay_live_test WITH (FORCE)"))
        conn.execute(text("CREATE DATABASE relay_live_test"))
    live = create_engine(url.set(database="relay_live_test"))
    pg["DUMP_CMD"] = "pg_dump -d relay_live_test --format=custom --no-owner"
    try:
        from alembic import command

        from conftest import alembic_config

        command.upgrade(
            alembic_config(url.set(database="relay_live_test").render_as_string(False)), "head"
        )
        with live.begin() as c:
            c.execute(
                text(
                    "INSERT INTO medicine "
                    "(id, name, form, strength, pack_size, criticality, edl_tiers) VALUES "
                    "('m-restore', 'Restore test', 'tablet', '1 mg', 10, 'essential', '[]')"
                )
            )
        assert run("backup.sh", env=pg).returncode == 0
        [good] = uploaded(pg)
        with live.begin() as c:
            c.execute(text("DELETE FROM medicine"))  # the disaster
        env = {**pg, "LIVE_DB": "relay_live_test"}
        r = run("restore.sh", str(good), "--replace-live-data", env=env)
        assert r.returncode == 0, r.stderr
        with create_engine(url.set(database="relay_live_test")).connect() as c:
            assert (
                c.execute(text("SELECT count(*) FROM medicine WHERE id='m-restore'")).scalar() == 1
            )
        assert any("pre-restore" in str(p) for p in uploaded(env))  # a safety copy was taken first
    finally:
        live.dispose()


@needs_pg_tools
def test_a_failed_safety_backup_aborts_a_live_restore_before_anything_is_dropped(
    pg: dict[str, str], engine: Engine
) -> None:
    assert run("backup.sh", env=pg).returncode == 0
    [dump] = uploaded(pg)
    env = {**pg, "UPLOAD_CMD": "false", "LIVE_DB": "relay_live_test"}
    r = run("restore.sh", str(dump), "--replace-live-data", env=env)
    assert r.returncode != 0 and "could not take a safety backup" in r.stderr


# ------------------------------------------------ the health beat
class _Ok(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200 if self.path == "/readyz" else 404)
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


def test_beat_reports_up_down_and_backup_age(box: dict[str, str]) -> None:
    server = http.server.HTTPServer(("127.0.0.1", 0), _Ok)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    data = Path(box["DATA_DIR"])
    (data / "deploy").mkdir()
    (data / "deploy" / "site_address").write_text("example.test\n")
    try:
        up = {**box, "BEAT_URL": f"http://127.0.0.1:{server.server_port}"}
        assert run("beat.sh", env=up).returncode == 0
        log = Path(box["STUB_LOG"]).read_text()
        assert "AppUp,Value=1" in log and "BackupAgeHours,Value=9999" in log  # never backed up
        (data / "last_backup_ok").write_text(str(int(__import__("time").time()) - 5 * 3600))
        Path(box["STUB_LOG"]).unlink()
        run("beat.sh", env=up)
        assert "BackupAgeHours,Value=5," in Path(box["STUB_LOG"]).read_text()
    finally:
        server.shutdown()
    Path(box["STUB_LOG"]).unlink()
    down = run("beat.sh", env={**box, "BEAT_URL": "http://127.0.0.1:9"})
    assert "AppUp,Value=0" in Path(box["STUB_LOG"]).read_text()
    assert "did not answer" in down.stderr


def test_a_metrics_outage_never_breaks_the_job(box: dict[str, str]) -> None:
    (Path(box["DATA_DIR"]) / "deploy").mkdir()
    r = run("beat.sh", env={**box, "AWS_CMD": "false", "BEAT_URL": "http://127.0.0.1:9"})
    assert r.returncode == 0 and "could not publish metric" in r.stderr
