"""Text vectors for postings and for the user's CV (pgvector).

Revision ID: 0007_cv_embeddings
Revises: 0006_outbox_trace_context
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from job_radar.db.vector import Vector

revision: str = "0007_cv_embeddings"
down_revision: str | None = "0006_outbox_trace_context"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DIMENSIONS = 384


def _now() -> sa.TextClause:
    return sa.text("now()")


def upgrade() -> None:
    # Needs a superuser owner (it is one in Compose and in the chart).
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "posting_embedding",
        sa.Column("posting_id", sa.BigInteger(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(_DIMENSIONS), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("embedded_at", sa.DateTime(timezone=True), server_default=_now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["posting_id"],
            ["core.posting.id"],
            name=op.f("fk_posting_embedding_posting_id_posting"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("posting_id", "model", name=op.f("pk_posting_embedding")),
        schema="core",
    )
    op.create_table(
        "profile_embedding",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(_DIMENSIONS), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("embedded_at", sa.DateTime(timezone=True), server_default=_now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["core.app_user.id"], name=op.f("fk_profile_embedding_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("user_id", "model", name=op.f("pk_profile_embedding")),
        schema="core",
    )
    # The embed command (app_core) writes these tables; the API only reads them.
    for table in ("posting_embedding", "profile_embedding"):
        op.execute(f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON core.{table} FROM app_api")


def downgrade() -> None:
    op.drop_table("profile_embedding", schema="core")
    op.drop_table("posting_embedding", schema="core")
