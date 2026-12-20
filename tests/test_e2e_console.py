"""A coordinator can run the demo case through the web console without the API docs (M6 exit).

Drives the real console in headless Chromium (scripts/e2e_demo.mjs) against a real server and a
freshly seeded database. Skipped when node or Playwright is missing, unless REQUIRE_E2E=1 (CI).
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from conftest import ROOT, TEST_DB_URL, alembic_config

REQUIRE = os.environ.get("REQUIRE_E2E") == "1"
SCRIPT = ROOT / "scripts" / "e2e_demo.mjs"


def _node_env() -> dict[str, str] | None:
    node = shutil.which("node")
    if node is None:
        return None
    env = dict(os.environ)
    npm = shutil.which("npm")
    if npm:
        root = subprocess.run([npm, "root", "-g"], capture_output=True, text=True, check=False)
        env["NODE_PATH"] = os.pathsep.join(
            filter(None, [root.stdout.strip(), env.get("NODE_PATH")])
        )
    probe = subprocess.run(
        [node, "-e", "require('playwright')"], env=env, capture_output=True, check=False, cwd=ROOT
    )
    return env if probe.returncode == 0 else None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def server() -> Iterator[str]:
    node_env = _node_env()
    if node_env is None:
        if REQUIRE:
            pytest.fail("REQUIRE_E2E=1 but node or Playwright is not installed")
        pytest.skip("node + playwright not installed")
    url = make_url(TEST_DB_URL)
    e2e_db = f"{url.database}_e2e"
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{e2e_db}"'))
        c.execute(text(f'CREATE DATABASE "{e2e_db}"'))
    admin.dispose()
    db_url = url.set(database=e2e_db).render_as_string(hide_password=False)
    from alembic import command

    command.upgrade(alembic_config(db_url), "head")
    port = _free_port()
    env = {
        **os.environ,
        "DATABASE_URL": db_url,
        "SIMULATED_NOW": "2026-12-01T08:00:00+00:00",
        "API_PORT": str(port),
        "DEMO_MODE": "true",
        "LLM_MODE": "replay",
    }
    seed = subprocess.run(
        [
            sys.executable,
            "-m",
            "aushadhi_relay.synth",
            "seed",
            "--reset",
            "--scenario",
            "s01-clean-transfer",
        ],
        env=env,
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    assert seed.returncode == 0, seed.stderr
    proc = subprocess.Popen(
        [sys.executable, "-m", "aushadhi_relay.api"],
        env=env,
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(base + "/healthz", timeout=1).read()
                break
            except OSError:
                time.sleep(0.5)
        else:
            pytest.fail("the API did not start")
        yield base
    finally:
        proc.terminate()
        proc.wait(timeout=30)
        with create_engine(
            url.set(database="postgres"), isolation_level="AUTOCOMMIT"
        ).connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{e2e_db}" WITH (FORCE)'))


def test_a_coordinator_can_run_the_demo_case_from_the_console(server: str, tmp_path: Path) -> None:
    node_env = _node_env()
    assert node_env is not None
    done = subprocess.run(
        ["node", str(SCRIPT), server, str(tmp_path)],
        env=node_env,
        capture_output=True,
        text=True,
        timeout=240,
        cwd=ROOT,
        check=False,
    )
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    for step in (
        "acted: Review and approve",
        "acted: Confirm dispatch",
        "acted: Confirm receipt",
        "e2e demo OK",
    ):
        assert step in out, out
