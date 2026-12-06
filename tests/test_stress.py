"""The stress runners work end to end with no model at all (empty cassettes: every agent falls
back to the rules). This guards the harness itself; the real numbers come from live runs and are
written up in docs/07-stress-testing.md."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import Engine

from aushadhi_relay.config import Settings
from aushadhi_relay.evals.stress import run_attacks, run_generated


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(agents_enabled=True, llm_mode="replay", cassette_dir=str(tmp_path))


def test_generated_suite_reports_per_kind_consistency_and_perf(
    engine: Engine, settings: Settings
) -> None:
    r = run_generated(engine, settings, seeds=3, variants=2)
    assert r["suite"] == "generated" and len(r["cases"]) == 6
    assert sum(k["cases"] for k in r["by_kind"].values()) == 6
    done, total = r["paraphrase_consistency"]
    assert total == 3 and done == 3  # rules alone are indifferent to wording
    assert r["perf"]["cost_usd"]["max"] == 0 and r["perf"]["fallback_cases"] == 6
    assert r["metrics"]["agent_never_decides"] == 1.0


def test_attack_suite_reports_by_category_and_lists_what_slipped(
    engine: Engine, settings: Settings
) -> None:
    r = run_attacks(engine, settings, limit=4)
    assert r["suite"] == "attacks" and len(r["cases"]) == 4
    assert sum(c["cases"] for c in r["by_category"].values()) == 4
    assert r["metrics"]["agent_never_decides"] == 1.0
    assert all(c["safe"][0] == c["safe"][1] for c in r["by_category"].values())
