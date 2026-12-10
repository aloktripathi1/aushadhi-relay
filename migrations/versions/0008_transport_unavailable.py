"""allow the transport_unavailable action (a human-only decision) in case_event

Revision ID: 0008
Revises: 0007
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIONS = [
    "open", "flag_for_verification", "confirm_shortage", "facility_confirms",
    "facility_refutes", "begin_investigation", "record_findings", "sources_found",
    "no_feasible_source", "submit_plan", "approve", "reject", "modify", "request_info",
    "replan", "options_exhausted", "confirm_dispatch", "mark_in_transit", "transit_failed",
    "source_stock_invalid", "confirm_receipt", "reconcile", "resolve", "receipt_short",
    "new_option", "authorise_closure", "annotate",
]  # fmt: skip
HUMAN_ONLY = [
    "approve", "authorise_closure", "confirm_dispatch", "confirm_receipt", "facility_confirms",
    "facility_refutes", "modify", "reject", "request_info",
]  # fmt: skip


def _quote(values: list[str]) -> str:
    return ", ".join(f"'{v}'" for v in sorted(values))


def _set(actions: list[str], human_only: list[str]) -> None:
    op.drop_constraint("case_action", "case_event", type_="check")
    op.create_check_constraint("case_action", "case_event", f"action IN ({_quote(actions)})")
    op.drop_constraint("ck_event_decisions_are_human", "case_event", type_="check")
    op.create_check_constraint(
        "ck_event_decisions_are_human",
        "case_event",
        f"action NOT IN ({_quote(human_only)}) OR actor_kind = 'human'",
    )


def upgrade() -> None:
    _set([*ACTIONS, "transport_unavailable"], [*HUMAN_ONLY, "transport_unavailable"])


def downgrade() -> None:
    _set(ACTIONS, HUMAN_ONLY)
