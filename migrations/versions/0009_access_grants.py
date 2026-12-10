"""access_grant: the allow-list that maps a verified Google email to a role (D-051)

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "access_grant",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("facility_id", sa.String(64), nullable=True),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(320), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "role IN ('facility_incharge', 'chc_medical_officer', 'store_manager', "
            "'district_officer')",
            name="ck_grant_role",
        ),
        sa.CheckConstraint("email = lower(email) AND email LIKE '%_@_%'", name="ck_grant_email"),
    )
    op.create_index("ux_grant_email", "access_grant", ["email"], unique=True)


def downgrade() -> None:
    op.drop_index("ux_grant_email", table_name="access_grant")
    op.drop_table("access_grant")
