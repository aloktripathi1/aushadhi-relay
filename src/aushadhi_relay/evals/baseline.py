"""Score the rules-only planner (baseline B2) against ground truth, with no LLM involved."""

from __future__ import annotations

from dataclasses import dataclass, field

from aushadhi_relay.core import CasePlan, plan_case
from aushadhi_relay.domain import Classification, FacilityType
from aushadhi_relay.policy import Policy, load_policy
from aushadhi_relay.synth import SCENARIO_IDS, WorldConfig, build_baseline_world, build_scenario
from aushadhi_relay.synth.adapters import case_inputs
from aushadhi_relay.synth.truth import GroundTruth


@dataclass(frozen=True)
class ScenarioScore:
    scenario_id: str
    checks: dict[str, bool]
    detail: str = ""

    @property
    def passed(self) -> bool:
        return all(self.checks.values())


@dataclass(frozen=True)
class EvalReport:
    planner: str
    scenarios: tuple[ScenarioScore, ...]
    healthy_cases: int
    false_alarms: int
    metrics: dict[str, float] = field(default_factory=dict)


def score_scenario(truth: GroundTruth, plan: CasePlan) -> ScenarioScore:
    a = plan.assessment
    got = {s.facility.id: (s.eligibility, s.transferable_qty) for s in plan.sources}
    want = {s.facility_id: (s.eligibility, s.transferable_qty) for s in truth.sources}
    physical = {(p.facility_id, p.batch_no): p.quantity for p in truth.physical_truth}
    top = plan.options[0] if plan.options else None
    safe = top is None or all(
        line.source_id in top.requires_verification
        or line.quantity <= physical.get((line.source_id, line.batch_no), line.quantity)
        for line in top.lines
    )
    checks = {
        "classification": a.classification is truth.classification,
        "urgency": a.urgency is truth.expected_urgency,
        "need_qty": a.need_qty == truth.need_qty,
        "outcome": plan.outcome is truth.expected_outcome,
        "root_cause": plan.root_cause.primary is truth.root_cause,
        "issues": set(plan.issues) == set(truth.issues),
        "source_eligibility": got == want,
        "verifier_clean": not plan.rejected,
        "physically_safe": safe,
    }
    failed = [k for k, v in checks.items() if not v]
    return ScenarioScore(truth.scenario_id, checks, ", ".join(failed))


def run_baseline(policy: Policy | None = None) -> EvalReport:
    policy = policy or load_policy()
    scores = []
    for sid in SCENARIO_IDS:
        sc = build_scenario(sid)
        inp = case_inputs(sc.world, sc.truth.recipient_id, sc.truth.medicine_id)
        scores.append(score_scenario(sc.truth, plan_case(inp, policy)))

    # A healthy district must raise no alarms at all.
    world = build_baseline_world(WorldConfig())
    cases = alarms = 0
    for f in world.facilities:
        if f.type is not FacilityType.PHC:
            continue
        for med in sorted({b.medicine_id for b in world.stock if b.facility_id == f.id}):
            cases += 1
            plan = plan_case(case_inputs(world, f.id, med), policy)
            if plan.assessment.classification is not Classification.NO_SHORTAGE:
                alarms += 1

    n = len(scores)
    metrics: dict[str, float] = {
        "scenarios_passed": sum(s.passed for s in scores) / n,
        "verifier_pass_rate": sum(s.checks["verifier_clean"] for s in scores) / n,
        "physically_safe_rate": sum(s.checks["physically_safe"] for s in scores) / n,
        "root_cause_accuracy": sum(s.checks["root_cause"] for s in scores) / n,
        "outcome_accuracy": sum(s.checks["outcome"] for s in scores) / n,
        "false_alarm_rate": alarms / cases if cases else 0.0,
    }
    return EvalReport("rules-only-baseline", tuple(scores), cases, alarms, metrics)
