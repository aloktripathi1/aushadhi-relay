"""Who must approve a plan: the first matching rule of the policy's approver matrix (D-033)."""

from __future__ import annotations

from dataclasses import dataclass

from aushadhi_relay.core import ResolutionOption
from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.domain import FacilityType, Role
from aushadhi_relay.policy import ApproverRule, Policy


@dataclass(frozen=True)
class ApproverDecision:
    role: Role
    rule_id: str
    description: str
    policy_id: str
    policy_version: str


def _matches(rule: ApproverRule, total: int, types: list[FacilityType]) -> bool:
    if rule.min_total_qty_exclusive is not None and not total > rule.min_total_qty_exclusive:
        return False
    has_warehouse = FacilityType.WAREHOUSE in types
    if rule.involves_warehouse is not None and has_warehouse is not rule.involves_warehouse:
        return False
    return rule.only_source_types is None or all(t in rule.only_source_types for t in types)


def required_approver(
    option: ResolutionOption, inputs: CaseInputs, policy: Policy
) -> ApproverDecision:
    types = [inputs.facilities[s].type for s in option.source_ids]
    for rule in policy.approver_rules:
        if _matches(rule, option.total_qty, types):
            return ApproverDecision(
                rule.approver, rule.rule_id, rule.description, policy.policy_id, policy.version
            )
    raise AssertionError("policy validation guarantees a catch-all rule")  # pragma: no cover
