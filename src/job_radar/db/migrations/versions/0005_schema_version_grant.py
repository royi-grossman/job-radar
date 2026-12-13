"""Let the application roles read the schema version.

Revision ID: 0005_schema_version_grant
Revises: 0004_user_watchlist_labels
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_schema_version_grant"
down_revision: str | None = "0004_user_watchlist_labels"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("GRANT SELECT ON public.alembic_version TO app_core, app_api")


def downgrade() -> None:
    op.execute("REVOKE SELECT ON public.alembic_version FROM app_core, app_api")
