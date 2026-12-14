"""Let an outbox row carry the trace it was written in.

Revision ID: 0006_outbox_trace_context
Revises: 0005_schema_version_grant
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_outbox_trace_context"
down_revision: str | None = "0005_schema_version_grant"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A W3C traceparent (text, 55 characters); empty when tracing is off.
    op.add_column("outbox", sa.Column("trace_context", sa.Text(), nullable=True), schema="ops")


def downgrade() -> None:
    op.drop_column("outbox", "trace_context", schema="ops")
