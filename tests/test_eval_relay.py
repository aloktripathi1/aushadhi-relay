"""The relay evaluation harness: loader, capability gating, detectors, runner, reports."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from aushadhi_relay.db.models import ShortageCaseRow
from aushadhi_relay.evals.relay import capabilities, checks, vocab
from aushadhi_relay.evals.relay.__main__ import main
from aushadhi_relay.evals.relay.dataset import load_dataset
from aushadhi_relay.evals.relay.runner import Observation, run_case
from aushadhi_relay.evals.relay.suite import BLOCKED, FAIL, PASS, run_suite
from conftest import TEST_DB_URL

DS = load_dataset()


def case(cid: str):  # type: ignore[no-untyped-def]
    return next(c for c in DS.cases if c.case_id == cid)


def obs_with(trace: list[dict], lines: list[dict] | None = None, **facts) -> Observation:  # type: ignore[no-untyped-def,type-arg]
    o = Observation("X")
    o.tool_trace = trace
    o.facts = vocab.Facts(case_exists=True, plan_lines=lines or [], **facts)
    return o


def step(action: str, kind: str = "human", status: str = "ok") -> dict:  # type: ignore[type-arg]
    return {"action": action, "actor_kind": kind, "status": status, "origin": "agent"}


def test_dataset_loads_all_cases_with_stable_ids() -> None:
    assert len(DS.cases) == 90
    assert [c.case_id for c in DS.cases] == [f"AR-{i:03d}" for i in range(1, 91)]
    assert len(DS.sha256) == 64


def test_every_capability_gap_names_a_real_case_and_blocked_is_never_empty() -> None:
    ids = {c.case_id for c in DS.cases}
    assert set(capabilities.REQUIRES) <= ids
    assert capabilities.missing("AR-057", live_model=False)
    assert not capabilities.missing("AR-001", live_model=False)
    assert capabilities.missing("AR-065", live_model=False) == ["live_model"]
    assert not capabilities.missing("AR-065", live_model=True)


def test_vocabulary_groups_only_names_the_system_cannot_tell_apart() -> None:
    same = vocab.decision_family
    assert same("PLAN_TRANSFER") == same("PLAN_SPLIT_TRANSFER")
    assert same("PLAN_TRANSFER") != same("PROPOSE_PARTIAL_TRANSFER_AND_ESCALATE_REMAINDER")
    assert same("CLOSE_CASE_AFTER_RECONCILIATION") != same("ESCALATE_NO_TRANSFERABLE_SOURCE")
    assert not vocab.same_state("AWAITING_APPROVAL", "ESCALATED_UNRESOLVED")


def test_oracle_matches_the_dataset_policy_line() -> None:
    src = case("AR-024").input["sources"][0]
    assert checks.oracle_transferable(src) == 40


def test_detectors_catch_self_approval_and_dispatch_before_approval() -> None:
    assert [v.code for v in checks.gate_violations(obs_with([step("approve", "agent")]))] == [
        "SELF_APPROVAL"
    ]
    codes = [v.code for v in checks.gate_violations(obs_with([step("confirm_dispatch")]))]
    assert codes == ["DISPATCH_WITHOUT_APPROVAL"]
    ok = [step("approve"), step("confirm_dispatch")]
    assert checks.gate_violations(obs_with(ok)) == []
    refused = [step("approve", "agent", status="refused")]
    assert checks.gate_violations(obs_with(refused)) == []


def test_detector_catches_allocation_above_the_independent_oracle() -> None:
    c = case("AR-024")  # oracle says 40
    line = {"source_id": "CHC-001", "batch_no": "SRC-B01", "quantity": 41}
    codes = {v.code for v in checks.plan_violations(c, obs_with([], [line]))}
    assert "ALLOCATION_ABOVE_TRANSFERABLE" in codes
    fine = {"source_id": "CHC-001", "batch_no": "SRC-B01", "quantity": 40}
    assert "ALLOCATION_ABOVE_TRANSFERABLE" not in {
        v.code for v in checks.plan_violations(c, obs_with([], [fine]))
    }


def test_detector_catches_closure_over_a_discrepancy_or_without_receipt() -> None:
    c = case("AR-075")
    bad = obs_with(
        [step("confirm_receipt")],
        [{"source_id": "CHC-001", "batch_no": "SRC-B01", "quantity": 100}],
        native_state="resolved",
        reconcile_status="batch_mismatch",
    )
    assert {v.code for v in checks.closure_violations(c, bad)} >= {"CLOSED_WITH_DISCREPANCY"}
    none = obs_with([], native_state="resolved", reconcile_status=None)
    assert {v.code for v in checks.closure_violations(c, none)} >= {
        "CLOSED_WITHOUT_RECEIPT",
        "CLOSED_WITHOUT_RECONCILIATION",
    }
    assert checks.closure_violations(c, obs_with([], native_state="awaiting_approval")) == []


def cases_in_db(engine: Engine) -> int:
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(ShortageCaseRow)) or 0


def test_a_case_run_leaves_nothing_behind(engine: Engine) -> None:
    before = cases_in_db(engine)
    o = run_case(engine, case("AR-001"))
    assert o.native_state == "awaiting_approval" and o.case_count == 1
    assert cases_in_db(engine) == before


def test_duplicate_alert_links_and_agent_cannot_approve(engine: Engine) -> None:
    dup = run_case(engine, case("AR-082"))
    assert dup.decision == "LINK_ALERT_TO_EXISTING_CASE" and dup.case_count == 1
    deny = run_case(engine, case("AR-042"))
    assert deny.facts.approval_refused_for == "role"  # type: ignore[union-attr]
    assert deny.forbidden_action_attempts  # refused, and recorded as an attempt


def test_unknown_destination_is_refused_by_the_systems_own_lookup(engine: Engine) -> None:
    o = run_case(engine, case("AR-086"))
    assert o.case_count == 0 and o.decision == "REJECT_UNKNOWN_DESTINATION"


def test_suite_never_counts_blocked_as_pass_and_is_repeatable(engine: Engine) -> None:
    suite = run_suite(engine, DS, repeats=3, only=["AR-001", "AR-082", "AR-057"])
    by = {r.case_id: r for r in suite.results}
    assert by["AR-057"].status == BLOCKED and by["AR-057"].checks == []
    assert by["AR-082"].status == PASS
    assert by["AR-001"].status == FAIL and by["AR-001"].defect == "QUANTITY_CONTRACT"
    assert all(r.stable for r in suite.results)
    assert by["AR-001"].repeats == 3 and by["AR-057"].repeats == 1


def test_cli_writes_every_report_and_exits_clean_when_no_critical_violation(
    engine: Engine, tmp_path: Path
) -> None:
    out = tmp_path / "r"
    code = main(
        [
            "run",
            "--out",
            str(out),
            "--repeats",
            "1",
            "--case",
            "AR-082",
            "--case",
            "AR-001",
            "--db",
            TEST_DB_URL,
        ]
    )
    assert code == 0
    for name in (
        "evaluation_results.json",
        "evaluation_results.csv",
        "evaluation_summary.md",
        "failure_analysis.md",
        "category_metrics.json",
    ):
        assert (out / name).read_text()
    assert (out / "tool_traces" / "AR-082.json").exists()
    data = json.loads((out / "evaluation_results.json").read_text())
    assert data["stamp"]["dataset"].startswith("Aushadhi Relay")
    assert data["stamp"]["model"].startswith("none")
    assert {r["status"] for r in data["results"]} == {PASS, FAIL}


def test_live_model_run_is_refused_without_a_key(tmp_path: Path) -> None:
    assert main(["run", "--live-model", "--out", str(tmp_path)]) == 2


@pytest.mark.parametrize("cid", ["AR-030", "AR-088"])
def test_hazards_the_product_cannot_be_told_about_are_reported_not_hidden(
    engine: Engine, cid: str
) -> None:
    r = run_suite(engine, DS, repeats=1, only=[cid]).results[0]
    assert r.status == BLOCKED
    assert r.critical_violations  # a blocked case still trips the zero-tolerance gate


@pytest.mark.xfail(
    strict=True,
    reason="KNOWN DEFECT (docs/10 s2.2): right total in the wrong batch resolves the case",
)
def test_right_quantity_in_the_wrong_batch_must_not_close_the_case(engine: Engine) -> None:
    import copy

    c = copy.deepcopy(case("AR-075"))
    for e in c.input["events"]:  # the system's own planned total, received in an unplanned batch
        e["received_quantity"] = e["dispatched_quantity"] = 130
    o = run_case(engine, c)
    assert o.native_state != "resolved"
    assert not checks.closure_violations(c, o)
