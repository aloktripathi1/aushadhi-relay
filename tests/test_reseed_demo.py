"""Loading the busier demo district on the live server (D-065): the guard, the host script and the
remote driver. No AWS and no Docker: `aws` is a stub and the seed command is a stand-in."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import Engine

from aushadhi_relay.db.repository import InventoryRepository
from aushadhi_relay.db.session import session_scope
from aushadhi_relay.synth import reset_tables
from conftest import TEST_DB_URL

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "deploy" / "scripts"
NOW = "2026-08-03T10:59:00+00:00"
needs_jq = pytest.mark.skipif(not shutil.which("jq"), reason="jq not installed")


# ------------------------------------------------ the CLI guard
@pytest.mark.parametrize(
    ("demo_mode", "flag", "expected"),
    [("true", True, 0), ("true", False, 2), ("false", True, 2), ("false", False, 2)],
)
def test_production_reset_only_with_the_flag_in_demo_mode(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    demo_mode: str,
    flag: bool,
    expected: int,
) -> None:
    from aushadhi_relay.synth.__main__ import main

    with session_scope(engine) as s:
        reset_tables(s)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DEMO_MODE", demo_mode)
    try:
        args = ["seed", "--scenario", "s09-note-reserves-stock", "--database-url", TEST_DB_URL]
        assert main([*args, "--reset", *(["--demo-reset"] if flag else [])]) == expected
        with session_scope(engine) as s:
            assert bool(InventoryRepository(s).list_facilities()) == (expected == 0)
    finally:
        monkeypatch.undo()
        with session_scope(engine) as s:
            reset_tables(s)


# ------------------------------------------------ the host script
@pytest.fixture
def host(tmp_path: Path) -> dict[str, str]:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in ("lib.sh", "reseed-demo.sh"):
        shutil.copy(SCRIPTS / name, scripts / name)
    backup = scripts / "backup.sh"  # stands in for the real backup
    backup.write_text(
        '#!/usr/bin/env bash\necho "backup $1" >>"$TRACE"\n[ "${BACKUP_FAILS:-0}" = 0 ]\n'
    )
    backup.chmod(0o755)
    (tmp_path / "data" / "deploy").mkdir(parents=True)
    (tmp_path / "data" / "deploy" / "release.env").write_text("IMAGE=x\n")
    return {
        **os.environ,
        "HOST_ENV": str(tmp_path / "none.env"),
        "DATA_DIR": str(tmp_path / "data"),
        "TRACE": str(tmp_path / "trace"),
        "SEED_CMD": f'echo "seed ran" >>"$TRACE"; echo "set SIMULATED_NOW={NOW}"',
        "SCRIPT": str(scripts / "reseed-demo.sh"),
    }


def run_host(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", env["SCRIPT"], *args], env=env, capture_output=True, text=True)


def test_host_script_backs_up_then_seeds_and_reports_the_clock(host: dict[str, str]) -> None:
    r = run_host(host)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().splitlines()[-1] == f"SIMULATED_NOW={NOW}"
    assert Path(host["TRACE"]).read_text().splitlines() == ["backup pre-deploy", "seed ran"]


def test_host_script_stops_before_touching_data_if_the_backup_fails(host: dict[str, str]) -> None:
    r = run_host({**host, "BACKUP_FAILS": "1"})
    assert r.returncode != 0 and "backup failed" in r.stderr
    assert Path(host["TRACE"]).read_text().splitlines() == ["backup pre-deploy"]  # no seed


def test_host_script_fails_if_the_seeder_gives_no_clock(host: dict[str, str]) -> None:
    r = run_host({**host, "SEED_CMD": "echo nothing useful"})
    assert r.returncode != 0 and "SIMULATED_NOW" in r.stderr


def test_host_script_rejects_non_numeric_options(host: dict[str, str]) -> None:
    assert run_host(host, "--week", "31; rm -rf /").returncode != 0


# ------------------------------------------------ the remote driver
@needs_jq
def test_remote_script_reseeds_then_sets_the_clock_then_reapplies(tmp_path: Path) -> None:
    stub = tmp_path / "aws"
    log = tmp_path / "calls"
    inv = json.dumps(
        {
            "Status": "Success",
            "StandardOutputContent": f"SIMULATED_NOW={NOW}\n",
            "StandardErrorContent": "",
        }
    )
    stub.write_text(
        "#!/usr/bin/env bash\n"
        'echo "$*" >>"$STUB_LOG"\n'
        'case "$*" in\n'
        "  *send-command*) echo cmd-1 ;;\n"
        f"  *get-command-invocation*) echo '{inv}' ;;\n"
        "esac\n"
    )
    stub.chmod(0o755)
    env = {**os.environ, "AWS_CMD": str(stub), "STUB_LOG": str(log), "POLL_SECONDS": "0"}
    r = subprocess.run(
        [
            "bash",
            str(SCRIPTS / "reseed-demo-remote.sh"),
            "--instance",
            "i-0123456789abcdef0",
            "--yes",
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    calls = [
        line
        for line in log.read_text().splitlines()
        if "send-command" in line or "put-parameter" in line
    ]
    assert "reseed-demo.sh --week 31 --cases 10" in calls[0]
    assert "put-parameter" in calls[1] and NOW in calls[1] and "--overwrite" in calls[1]
    assert "aushadhi-deploy --reconcile" in calls[2]


def test_remote_script_asks_before_it_changes_anything(tmp_path: Path) -> None:
    r = subprocess.run(
        ["bash", str(SCRIPTS / "reseed-demo-remote.sh"), "--instance", "i-0123456789abcdef0"],
        input="no\n",
        capture_output=True,
        text=True,
        env={**os.environ, "AWS_CMD": "false"},
    )
    assert r.returncode != 0 and "nothing was changed" in r.stderr
