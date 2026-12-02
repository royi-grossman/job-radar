"""First schema: core, ops and pii, the tables parts 0-4 need, and grants

Revision ID: 0001
Revises:
Create Date: 2026-12-01 22:10:41.441647
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


APP_ROLES = ("app_core", "app_api")


def _check_roles_exist() -> None:
    found = {
        row[0]
        for row in op.get_bind().execute(
            sa.text("SELECT rolname FROM pg_roles WHERE rolname = ANY(:names)"),
            {"names": list(APP_ROLES)},
        )
    }
    missing = [role for role in APP_ROLES if role not in found]
    if missing:
        raise RuntimeError(
            "Missing database roles: "
            + ", ".join(missing)
            + ". Create them first with deploy/postgres/roles.sql "
            "(the Compose init script does this on a fresh volume)."
        )


def _grant_tables_and_sequences(schema: str, role: str) -> None:
    op.execute(f"GRANT USAGE ON SCHEMA {schema} TO {role}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {schema} TO {role}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {schema} TO {role}")
    # Tables and sequences created by later migrations get the same grants.
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} GRANT USAGE, SELECT ON SEQUENCES TO {role}"
    )


def upgrade() -> None:
    _check_roles_exist()
    for schema in ("core", "ops", "pii"):
        op.execute(f"CREATE SCHEMA {schema}")

    op.create_table(
        "company",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("company_number", sa.Text(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_he", sa.Text(), nullable=True),
        sa.Column("legal_name_he", sa.Text(), nullable=True),
        sa.Column("domain", sa.Text(), nullable=True),
        sa.Column("careers_url", sa.Text(), nullable=True),
        sa.Column("size", sa.Text(), nullable=True),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column("employer_type", sa.Text(), nullable=True),
        sa.Column("registry_status", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=True),
        sa.Column("watchlisted", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "field_sources",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company")),
        sa.UniqueConstraint("company_number", name=op.f("uq_company_company_number")),
        schema="core",
    )
    op.create_table(
        "source_cursor",
        sa.Column("source_key", sa.Text(), nullable=False),
        sa.Column("cursor", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("source_key", name=op.f("pk_source_cursor")),
        schema="ops",
    )
    op.create_table(
        "ats_board",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("ats", sa.Text(), nullable=False),
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column(
            "extra",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("found_by", sa.Text(), nullable=False),
        sa.Column("match_score", sa.REAL(), nullable=True),
        sa.Column("etag", sa.Text(), nullable=True),
        sa.Column("tier", sa.Text(), server_default="normal", nullable=False),
        sa.Column("status", sa.Text(), server_default="pending_review", nullable=False),
        sa.Column(
            "consecutive_failures", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("last_polled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("newest_posting_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "ats IN ('greenhouse', 'comeet', 'lever')", name=op.f("ck_ats_board_ats")
        ),
        sa.CheckConstraint(
            "status IN ('pending_review', 'ok', 'stale', 'unhealthy', 'paused', 'off')",
            name=op.f("ck_ats_board_status"),
        ),
        sa.CheckConstraint("tier IN ('fast', 'normal', 'stale')", name=op.f("ck_ats_board_tier")),
        sa.ForeignKeyConstraint(
            ["company_id"], ["core.company.id"], name=op.f("fk_ats_board_company_id_company")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ats_board")),
        sa.UniqueConstraint("ats", "token", name=op.f("uq_ats_board_ats_token")),
        schema="core",
    )
    op.create_table(
        "company_change",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("source_key", sa.Text(), nullable=False),
        sa.Column("field", sa.Text(), nullable=False),
        sa.Column("old_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=True),
        sa.Column(
            "at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["company_id"], ["core.company.id"], name=op.f("fk_company_change_company_id_company")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company_change")),
        schema="core",
    )
    op.create_index("ix_company_change_at", "company_change", ["at"], unique=False, schema="core")
    op.create_table(
        "company_source_row",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("source_key", sa.Text(), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("is_current", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["core.company.id"],
            name=op.f("fk_company_source_row_company_id_company"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company_source_row")),
        schema="core",
    )
    op.create_index(
        "uq_company_source_row_current",
        "company_source_row",
        ["source_key", "source_ref"],
        unique=True,
        schema="core",
        postgresql_where=sa.text("is_current"),
    )
    op.create_table(
        "posting",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("location", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("in_israel", sa.Boolean(), nullable=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("apply_url", sa.Text(), nullable=True),
        sa.Column("department", sa.Text(), nullable=True),
        sa.Column("body_text", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "field_sources",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["company_id"], ["core.company.id"], name=op.f("fk_posting_company_id_company")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_posting")),
        schema="core",
    )
    op.create_index(
        "ix_posting_open_first_seen_at",
        "posting",
        [sa.literal_column("first_seen_at DESC")],
        unique=False,
        schema="core",
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.create_table(
        "posting_source_row",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("source_key", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("board_id", sa.BigInteger(), nullable=True),
        sa.Column("posting_id", sa.BigInteger(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("location", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("apply_url", sa.Text(), nullable=True),
        sa.Column("body_text", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("department", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("missed_runs", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.ForeignKeyConstraint(
            ["board_id"],
            ["core.ats_board.id"],
            name=op.f("fk_posting_source_row_board_id_ats_board"),
        ),
        sa.ForeignKeyConstraint(
            ["posting_id"],
            ["core.posting.id"],
            name=op.f("fk_posting_source_row_posting_id_posting"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_posting_source_row")),
        sa.UniqueConstraint(
            "source_key", "external_id", name=op.f("uq_posting_source_row_source_key_external_id")
        ),
        schema="core",
    )
    op.create_index(
        "ix_posting_source_row_open_board",
        "posting_source_row",
        ["board_id"],
        unique=False,
        schema="core",
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.create_table(
        "source_run",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("source_key", sa.Text(), nullable=False),
        sa.Column("board_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("requests", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("items_new", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("items_changed", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("items_closed", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("raw_key", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'ok', 'not_modified', 'failed', 'blocked')",
            name=op.f("ck_source_run_status"),
        ),
        sa.ForeignKeyConstraint(
            ["board_id"], ["core.ats_board.id"], name=op.f("fk_source_run_board_id_ats_board")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_run")),
        schema="ops",
    )
    op.create_index(
        "ix_source_run_board_id_started_at",
        "source_run",
        ["board_id", sa.literal_column("started_at DESC")],
        unique=False,
        schema="ops",
    )

    # Privacy fence: the workers' role (app_core) gets nothing on pii.
    op.execute("REVOKE ALL ON SCHEMA pii FROM PUBLIC")
    for schema in ("core", "ops"):
        for role in APP_ROLES:
            _grant_tables_and_sequences(schema, role)
    _grant_tables_and_sequences("pii", "app_api")


def downgrade() -> None:
    # Dropping a schema also removes its grants and default privileges.
    # The roles belong to the init script and stay.
    op.drop_table("source_run", schema="ops")
    op.drop_table("posting_source_row", schema="core")
    op.drop_table("posting", schema="core")
    op.drop_table("company_source_row", schema="core")
    op.drop_table("company_change", schema="core")
    op.drop_table("ats_board", schema="core")
    op.drop_table("source_cursor", schema="ops")
    op.drop_table("company", schema="core")
    for schema in ("pii", "ops", "core"):
        op.execute(f"DROP SCHEMA {schema}")
