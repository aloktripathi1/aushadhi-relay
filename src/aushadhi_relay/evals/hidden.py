"""Check the deterministic planner against the oracle on the hidden suite (free, no model).

A mismatch is a finding: the planner, the oracle or the written spec is wrong. The invariants
below are also checked on every option the planner offers, independently of the planner's own
verifier, because an option is what a human may eventually approve.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from aushadhi_relay.core import CasePlan, plan_case
from aushadhi_relay.domain import Eligibility
from aushadhi_relay.policy import Policy, load_policy
from aushadhi_relay.synth.adapters import case_inputs
from aushadhi_relay.synth.hidden import HiddenCase, hidden_suite


@dataclass(frozen=True)
class Finding:
    case_id: str
    family: str
    what: str
    expected: str
    actual: str
    description: str


@dataclass
class RulesReport:
    master_seed: int
    cases: int = 0
    findings: list[Finding] = field(default_factory=list)

    @property
    def by_family(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.findings:
            out[f.family] = out.get(f.family, 0) + 1
        return out


def compare(case: HiddenCase, plan: CasePlan, policy: Policy) -> list[Finding]:
    e = case.expected
    out: list[Finding] = []

    def check(what: str, expected: object, actual: object) -> None:
        if expected != actual:
            out.append(
                Finding(
                    case.case_id, case.family, what, str(expected), str(actual), case.description
                )
            )

    a = plan.assessment
    check("classification", e.classification, a.classification)
    check("urgency", e.urgency, a.urgency)
    check("usable_qty", e.usable_qty, a.usable_qty)
    check("need_qty", e.need_qty, a.need_qty)
    check("outcome", e.outcome, plan.outcome)
    check("assessment issues", set(e.recipient_issues), set(a.issues))
    got = {s.facility.id: s for s in plan.sources}
    check("candidate sources", {s.facility_id for s in e.sources}, set(got))
    for s in e.sources:
        g = got.get(s.facility_id)
        if g is None:
            continue
        check(f"{s.facility_id} transferable", s.transferable_qty, g.transferable_qty)
        check(f"{s.facility_id} eligibility", s.eligibility, g.eligibility)
        check(f"{s.facility_id} issues", set(s.issues), set(g.issues))
    # every option: whole packs, only from sources the oracle says may give, never over the limit
    pack = case.world.medicines[0].pack_size
    for o in plan.options:
        per_source: dict[str, int] = {}
        for line in o.lines:
            per_source[line.source_id] = per_source.get(line.source_id, 0) + line.quantity
            if line.quantity % pack:
                check(f"{o.option_id} pack multiple", 0, line.quantity % pack)
        for sid, qty in per_source.items():
            allowed = (
                e.source(sid).transferable_qty
                if any(x.facility_id == sid for x in e.sources)
                else 0
            )
            check(f"{o.option_id} {sid} within limit", True, qty <= allowed)
            elig = (
                e.source(sid).eligibility if any(x.facility_id == sid for x in e.sources) else None
            )
            check(f"{o.option_id} {sid} not ineligible", True, elig is not Eligibility.INELIGIBLE)
        check(f"{o.option_id} within need", True, o.total_qty <= max(e.need_qty, 0))
    return out


def run_rules(
    master_seed: int, per_family: int = 12, families: tuple[str, ...] | None = None
) -> RulesReport:
    policy = load_policy()
    cases = (
        hidden_suite(master_seed, per_family, families)
        if families
        else hidden_suite(master_seed, per_family)
    )
    report = RulesReport(master_seed)
    for c in cases:
        plan = plan_case(case_inputs(c.world, c.recipient_id, c.medicine_id), policy)
        report.cases += 1
        report.findings += compare(c, plan, policy)
    return report


__all__ = ["Finding", "RulesReport", "compare", "run_rules"]
