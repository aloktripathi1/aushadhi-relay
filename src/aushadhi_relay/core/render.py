"""Plain-text rendering of a plan: every number is shown with the arithmetic behind it."""

from __future__ import annotations

from aushadhi_relay.core.inputs import CaseInputs
from aushadhi_relay.core.planner import CasePlan


def render_plan(plan: CasePlan, inputs: CaseInputs) -> str:
    a = plan.assessment
    name = inputs.facilities
    cover = "n/a" if a.reported_cover_days is None else f"{a.reported_cover_days:.1f} days"
    out = [
        f"CASE  {inputs.medicine.name} at {inputs.recipient.name} ({plan.recipient_id})",
        f"  policy {plan.policy_id} (synthetic)   as of {inputs.now:%Y-%m-%d %H:%M} UTC",
        f"  classification: {a.classification.value}   urgency: "
        f"{a.urgency.value if a.urgency else 'unknown'}   cover: {cover}   need: {a.need_qty}",
        f"  calc: {a.calc}",
        f"  likely cause: {plan.root_cause.primary.value}",
    ]
    for f in plan.root_cause.findings:
        out.extend(f"    - {f.cause.value}: {e}" for e in f.evidence)
    if plan.issues:
        out.append("  data issues: " + ", ".join(i.value for i in plan.issues))
    out.append(f"OUTCOME  {plan.outcome.value}")
    for o in plan.options:
        srcs = ", ".join(name[s].name if s in name else s for s in o.source_ids)
        out.append(
            f"  #{o.rank} {o.kind.value}: {o.total_qty}/{o.need_qty} units from {srcs}"
            + (
                f"  [verify first: {', '.join(o.requires_verification)}]"
                if o.requires_verification
                else ""
            )
        )
        out.extend(f"      - {t}" for t in o.tradeoffs)
    if not plan.options and plan.outcome.value in ("transfer_possible", "escalate"):
        out.append("  no safe transfer found; escalate to the district officer")
    out.append("  (decision support only: a human must approve any transfer)")
    return "\n".join(out)
