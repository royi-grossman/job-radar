"""Users, the watchlist and golden labels: per-user tables in schema core.

Revision ID: 0004_user_watchlist_labels
Revises: 0003_posting_facts
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from job_radar.classify.api import RoleFamily

revision: str = "0004_user_watchlist_labels"
down_revision: str | None = "0003_posting_facts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_TABLES = ("app_user", "watched_company", "watched_posting", "golden_label")
_FAMILIES = ", ".join(f"'{family.value}'" for family in RoleFamily)


def _now() -> sa.TextClause:
    return sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "app_user",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_user")),
        schema="core",
    )
    op.create_table(
        "watched_company",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("watched_at", sa.DateTime(timezone=True), server_default=_now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["core.app_user.id"], name=op.f("fk_watched_company_user_id_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["company_id"], ["core.company.id"], name=op.f("fk_watched_company_company_id_company")
        ),
        sa.PrimaryKeyConstraint("user_id", "company_id", name=op.f("pk_watched_company")),
        schema="core",
    )
    op.create_index(
        "ix_watched_company_company_id", "watched_company", ["company_id"], schema="core"
    )
    op.create_table(
        "watched_posting",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("posting_id", sa.BigInteger(), nullable=False),
        sa.Column("watched_at", sa.DateTime(timezone=True), server_default=_now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["core.app_user.id"], name=op.f("fk_watched_posting_user_id_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["posting_id"], ["core.posting.id"], name=op.f("fk_watched_posting_posting_id_posting")
        ),
        sa.PrimaryKeyConstraint("user_id", "posting_id", name=op.f("pk_watched_posting")),
        schema="core",
    )
    op.create_table(
        "golden_label",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("posting_id", sa.BigInteger(), nullable=False),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("role_family", sa.Text(), nullable=True),
        sa.Column("min_years", sa.Integer(), nullable=True),
        sa.Column("labelled_at", sa.DateTime(timezone=True), server_default=_now(), nullable=False),
        sa.CheckConstraint(
            "verdict IN ('fit', 'unfit', 'unclear', 'skipped')",
            name=op.f("ck_golden_label_verdict"),
        ),
        sa.CheckConstraint(
            f"role_family IN ({_FAMILIES})", name=op.f("ck_golden_label_role_family")
        ),
        sa.CheckConstraint("min_years >= 0", name=op.f("ck_golden_label_min_years")),
        sa.CheckConstraint(
            "verdict = 'skipped' OR role_family IS NOT NULL",
            name=op.f("ck_golden_label_role_family_required"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["core.app_user.id"], name=op.f("fk_golden_label_user_id_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["posting_id"], ["core.posting.id"], name=op.f("fk_golden_label_posting_id_posting")
        ),
        sa.PrimaryKeyConstraint("user_id", "posting_id", name=op.f("pk_golden_label")),
        schema="core",
    )
    op.execute(sa.text("CREATE INDEX ix_company_lower_name_id ON core.company (lower(name), id)"))
    op.execute("INSERT INTO core.app_user (name) VALUES ('owner')")
    # Expand step: the old flag stays, but nothing reads it any more.
    op.execute(
        "INSERT INTO core.watched_company (user_id, company_id) "
        "SELECT (SELECT min(id) FROM core.app_user), id FROM core.company WHERE watchlisted"
    )
    # The default privileges give both roles write access to new core tables. The workers
    # (app_core) only read these tables: the API owns them.
    for table in _NEW_TABLES:
        op.execute(f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON core.{table} FROM app_core")


def downgrade() -> None:
    op.execute("DROP INDEX core.ix_company_lower_name_id")
    for table in ("golden_label", "watched_posting", "watched_company", "app_user"):
        op.drop_table(table, schema="core")
