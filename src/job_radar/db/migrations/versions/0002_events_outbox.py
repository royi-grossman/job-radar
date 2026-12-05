"""Events: transactional outbox + idempotent consumer. [Seaglass]

Revision ID: 0002_events_outbox
Revises: 0001
Create Date: 2026-12-05

``ops.outbox`` (event queue; relay marks ``published_at`` after publish) and
``ops.processed_event`` (idempotent consumer; PK ``(consumer, event_id)``;
``at`` default now(); insert ``ON CONFLICT DO NOTHING``; no retention). Grants
for ``app_core`` + ``app_api``; relay + consumers run as ``app_core``.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_events_outbox"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLES = ("app_core", "app_api")
EVENTS_TABLES = ("ops.outbox", "ops.processed_event")


def upgrade() -> None:
    op.create_table(
        "outbox",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("topic", sa.Text(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_outbox")),
        schema="ops",
    )
    op.create_index(
        "ix_outbox_unpublished",
        "outbox",
        ["id"],
        unique=False,
        schema="ops",
        postgresql_where=sa.text("published_at IS NULL"),
    )
    op.create_table(
        "processed_event",
        sa.Column("consumer", sa.Text(), nullable=False),
        sa.Column("event_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("consumer", "event_id", name=op.f("pk_processed_event")),
        schema="ops",
    )

    # Grants: relay + consumers (app_core) and API (app_api) may use events tables.
    for role in APP_ROLES:
        op.execute(f"GRANT USAGE ON SCHEMA ops TO {role}")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(EVENTS_TABLES)} TO {role}")
        op.execute(f"GRANT USAGE, SELECT ON SEQUENCE ops.outbox_id_seq TO {role}")
        op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA ops TO {role}")
        # Tables/sequences created later get the same grants (matches 0001).
        op.execute(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA ops "
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}"
        )
        op.execute(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA ops GRANT USAGE, SELECT ON SEQUENCES TO {role}"
        )


def downgrade() -> None:
    op.drop_table("processed_event", schema="ops")
    op.drop_index("ix_outbox_unpublished", table_name="outbox", schema="ops")
    op.drop_table("outbox", schema="ops")
