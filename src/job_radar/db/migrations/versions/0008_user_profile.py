"""What each user is looking for: the profile behind fit and score.

Revision ID: 0008_user_profile
Revises: 0007_cv_embeddings
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision: str = "0008_user_profile"
down_revision: str | None = "0007_cv_embeddings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_profile",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("target_families", ARRAY(sa.Text()), nullable=False),
        sa.Column("seniority", ARRAY(sa.Text()), nullable=False),
        sa.Column("min_years", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("max_years", sa.Integer(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("min_years >= 0", name=op.f("ck_user_profile_min_years")),
        sa.CheckConstraint("max_years >= 0", name=op.f("ck_user_profile_max_years")),
        sa.CheckConstraint(
            "max_years IS NULL OR min_years <= max_years", name=op.f("ck_user_profile_years_order")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["core.app_user.id"],
            name=op.f("fk_user_profile_user_id_app_user"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_user_profile")),
        schema="core",
    )
    # The API owns this table; the workers and the MCP server (app_core) only read it.
    op.execute("REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON core.user_profile FROM app_core")


def downgrade() -> None:
    op.drop_table("user_profile", schema="core")
