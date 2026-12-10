"""The rules-only planner (baseline B2): assess, find sources, build options, verify, decide.

No language model is involved. This is the yardstick the agent must beat, and the safety
net it must pass through.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from aushadhi_relay.core.assess import ShortageAssessment, assess_shortage
from aushadhi_relay.core.eligibility import SourceAssessment, assess_source, candidate_sources
from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.core.options import ResolutionOption, build_options
from aushadhi_relay.core.rootcause import RootCauseAssessment, infer_root_cause
from aushadhi_relay.core.verifier import Violation, verify_option
from aushadhi_relay.domain import Classification, IssueCode, PlanOutcome
from aushadhi_relay.policy import Policy


@dataclass(frozen=True)
class RejectedOption:
    option: ResolutionOption
    violations: tuple[Violation, ...]


@dataclass(frozen=True)
class CasePlan:
    recipient_id: str
    medicine_id: str
    policy_id: str
    assessment: ShortageAssessment
    root_cause: RootCauseAssessment
    sources: tuple[SourceAssessment, ...]
    options: tuple[ResolutionOption, ...]  # ranked, every one verified
    rejected: tuple[RejectedOption, ...]  # options the verifier refused (should be empty)
    outcome: PlanOutcome
    issues: tuple[IssueCode, ...]  # recipient issues plus every source's issues


def plan_case(inputs: CaseInputs, policy: Policy, *, credit_qty: int = 0) -> CasePlan:
    """`credit_qty`: units already received in earlier, short deliveries of this case. The stock
    of record does not show them yet, so the need is reduced by them (D-048)."""
    assessment = assess_shortage(inputs, policy)
    if credit_qty > 0 and assessment.need_qty > 0:
        remaining = max(0, assessment.need_qty - credit_qty)
        assessment = replace(
            assessment,
            need_qty=remaining,
            calc=f"{assessment.calc}; less {credit_qty} units already received for this case",
        )
    root = infer_root_cause(inputs, assessment, policy)
    sources = tuple(assess_source(inputs, f, policy) for f in candidate_sources(inputs))

    candidates = build_options(inputs, assessment, list(sources), policy)
    options: list[ResolutionOption] = []
    rejected: list[RejectedOption] = []
    for opt in candidates:
        violations = verify_option(opt, inputs, policy)
        if violations:
            rejected.append(RejectedOption(opt, violations))
        else:
            options.append(opt)

    if assessment.classification is Classification.NO_SHORTAGE:
        outcome = PlanOutcome.NO_ACTION
    elif assessment.classification is Classification.ALERT_NEEDS_VERIFICATION:
        outcome = PlanOutcome.VERIFY_FIRST
    elif any(o.total_qty > 0 for o in options):
        outcome = PlanOutcome.TRANSFER_POSSIBLE
    else:
        outcome = PlanOutcome.ESCALATE

    issues = set(assessment.issues)
    for s in sources:
        issues.update(s.issues)
    return CasePlan(
        recipient_id=inputs.recipient.id,
        medicine_id=inputs.medicine.id,
        policy_id=policy.policy_id,
        assessment=assessment,
        root_cause=root,
        sources=sources,
        options=tuple(options),
        rejected=tuple(rejected),
        outcome=outcome,
        issues=tuple(sorted(issues, key=lambda i: i.value)),
    )
