from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from aushadhi_relay.core import plan_case
from aushadhi_relay.evals.__main__ import main
from aushadhi_relay.evals.baseline import run_baseline, score_scenario
from aushadhi_relay.policy import load_policy
from aushadhi_relay.synth import build_scenario
from aushadhi_relay.synth.adapters import case_inputs


def test_baseline_reproduces_every_answer_key_with_no_false_alarms() -> None:
    report = run_baseline()
    assert [s.scenario_id for s in report.scenarios if not s.passed] == []
    assert report.false_alarms == 0 and report.healthy_cases > 100
    assert report.metrics["scenarios_passed"] == 1.0


def test_scorer_detects_a_wrong_answer() -> None:
    """A scorer that cannot fail proves nothing: corrupt the truth and expect a failure."""
    sc = build_scenario("s01-clean-transfer")
    plan = plan_case(
        case_inputs(sc.world, sc.truth.recipient_id, sc.truth.medicine_id), load_policy()
    )
    wrong = sc.truth.model_copy(update={"need_qty": sc.truth.need_qty + 10})
    score = score_scenario(wrong, plan)
    assert not score.passed and score.checks["need_qty"] is False
    assert score.detail == "need_qty"
    assert replace(score).checks["classification"] is True


def test_cli_writes_json_and_renders_a_plan(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    out = tmp_path / "r.json"
    assert main(["baseline", "--json", str(out)]) == 0
    assert json.loads(out.read_text())["metrics"]["scenarios_passed"] == 1.0
    assert main(["plan", "s04-near-expiry"]) == 0
    text = capsys.readouterr().out
    assert "OUTCOME" in text and "a human must approve" in text
