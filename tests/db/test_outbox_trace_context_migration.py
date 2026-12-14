"""The outbox gets a nullable ``trace_context`` column; the migration is additive."""

import pytest
from sqlalchemy import text

from tests.conftest import MigratedDb, run_alembic

pytestmark = pytest.mark.integration

BEFORE = "0005_schema_version_grant"


def _column(db: MigratedDb) -> tuple[str, str] | None:
    with db.owner.connect() as conn:
        row = conn.execute(
            text(
                "SELECT data_type, is_nullable FROM information_schema.columns "
                "WHERE table_schema = 'ops' AND table_name = 'outbox' "
                "AND column_name = 'trace_context'"
            )
        ).first()
    return None if row is None else (row[0], row[1])


def _insert_row(db: MigratedDb) -> None:
    with db.owner.begin() as conn:
        conn.execute(text("INSERT INTO ops.outbox (topic, key) VALUES ('source.run', '1')"))


def test_the_column_is_nullable_text(migrated_db: MigratedDb) -> None:
    assert _column(migrated_db) == ("text", "YES")


def test_up_and_down_keep_the_existing_rows(migrated_db: MigratedDb) -> None:
    run_alembic(migrated_db.owner_url, "downgrade", BEFORE)
    assert _column(migrated_db) is None
    _insert_row(migrated_db)

    run_alembic(migrated_db.owner_url, "upgrade", "head")

    assert _column(migrated_db) == ("text", "YES")
    with migrated_db.owner.connect() as conn:
        rows = conn.execute(text("SELECT id, trace_context FROM ops.outbox")).all()
    assert [row[1] for row in rows] == [None]


def test_the_application_roles_can_read_and_write_it(migrated_db: MigratedDb) -> None:
    with migrated_db.core.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ops.outbox (topic, key, trace_context) VALUES ('source.run', '1', 'x')"
            )
        )
    with migrated_db.api.connect() as conn:
        assert conn.execute(text("SELECT trace_context FROM ops.outbox")).scalar_one() == "x"
