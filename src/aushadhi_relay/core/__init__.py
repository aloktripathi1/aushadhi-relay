"""Deterministic core: pure functions over plain data. No I/O, no clock, no LLM."""

from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.core.options import OptionKind, ResolutionOption, TransferLine
from aushadhi_relay.core.planner import CasePlan, plan_case
from aushadhi_relay.core.render import render_plan
from aushadhi_relay.core.verifier import Violation, ViolationCode, verify_option

__all__ = [
    "CaseInputs",
    "CasePlan",
    "OptionKind",
    "ResolutionOption",
    "TransferLine",
    "Violation",
    "ViolationCode",
    "plan_case",
    "render_plan",
    "verify_option",
]
