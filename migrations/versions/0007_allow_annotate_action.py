"""allow the annotate action in case_event

Revision ID: 0007
Revises: 0006
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIONS = [
    "open", "flag_for_verification", "confirm_shortage", "facility_confirms",
    "facility_refutes", "begin_investigation", "record_findings", "sources_found",
    "no_feasible_source", "submit_plan", "approve", "reject", "modify", "request_info",
    "replan", "options_exhausted", "confirm_dispatch", "mark_in_transit", "transit_failed",
    "source_stock_invalid", "confirm_receipt", "reconcile", "resolve", "receipt_short",
    "new_option", "authorise_closure",
]  # fmt: skip


def _set(actions: list[str]) -> None:
    op.drop_constraint("case_action", "case_event", type_="check")
    listed = ", ".join(f"'{a}'" for a in actions)
    op.create_check_constraint("case_action", "case_event", f"action IN ({listed})")


def upgrade() -> None:
    _set([*ACTIONS, "annotate"])


def downgrade() -> None:
    _set(ACTIONS)
