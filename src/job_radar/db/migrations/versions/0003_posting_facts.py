"""Posting facts: core.posting_facts, one row of classifier facts per golden posting.

Revision ID: 0003_posting_facts
Revises: 0002_events_outbox
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_posting_facts"
down_revision: str | None = "0002_events_outbox"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "posting_facts",
        sa.Column("posting_id", sa.BigInteger(), nullable=False),
        sa.Column("role_family", sa.Text(), nullable=False),
        sa.Column("min_years", sa.Integer(), nullable=True),
        sa.Column("seniority", sa.Text(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("rules_version", sa.Text(), nullable=False),
        sa.Column(
            "classified_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["posting_id"], ["core.posting.id"], name=op.f("fk_posting_facts_posting_id_posting")
        ),
        sa.PrimaryKeyConstraint("posting_id", name=op.f("pk_posting_facts")),
        schema="core",
    )
    op.create_index("ix_posting_facts_role_family", "posting_facts", ["role_family"], schema="core")
    op.create_index("ix_posting_facts_method", "posting_facts", ["method"], schema="core")
    # The classifier (app_core) writes the facts; the API (app_api) reads them.
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON core.posting_facts TO app_core")
    op.execute("GRANT SELECT ON core.posting_facts TO app_api")
    # The default privileges from the first migration give app_api write access to new core
    # tables; only the classifier writes facts, so take that back here.
    op.execute("REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON core.posting_facts FROM app_api")


def downgrade() -> None:
    op.drop_index("ix_posting_facts_method", table_name="posting_facts", schema="core")
    op.drop_index("ix_posting_facts_role_family", table_name="posting_facts", schema="core")
    op.drop_table("posting_facts", schema="core")
