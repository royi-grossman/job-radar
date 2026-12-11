"""The posting facts table: upgrade and downgrade, columns, indexes and grants."""

import pytest
from sqlalchemy import text

from tests.classify.acceptance.consumer_support import add_company, add_posting
from tests.conftest import MigratedDb, run_alembic

pytestmark = pytest.mark.integration

BEFORE_FACTS = "0002_events_outbox"


def _table_exists(db: MigratedDb) -> bool:
    with db.owner.connect() as conn:
        return bool(
            conn.execute(text("SELECT to_regclass('core.posting_facts') IS NOT NULL")).scalar_one()
        )


def _columns(db: MigratedDb) -> dict[str, tuple[str, str]]:
    with db.owner.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                "WHERE table_schema = 'core' AND table_name = 'posting_facts'"
            )
        )
        return {str(r[0]): (str(r[1]), str(r[2])) for r in rows}


def test_upgrade_on_an_empty_database_creates_the_table_and_downgrade_drops_it(
    fresh_db: MigratedDb,
) -> None:
    run_alembic(fresh_db.owner_url, "upgrade", "head")
    assert _table_exists(fresh_db)
    run_alembic(fresh_db.owner_url, "downgrade", BEFORE_FACTS)
    assert not _table_exists(fresh_db)
    run_alembic(fresh_db.owner_url, "upgrade", "head")
    assert _table_exists(fresh_db)


def test_upgrade_and_downgrade_keep_existing_postings(fresh_db: MigratedDb) -> None:
    run_alembic(fresh_db.owner_url, "upgrade", BEFORE_FACTS)
    company = add_company(fresh_db.owner)
    first = add_posting(fresh_db.owner, "Backend Developer", "text", company)
    second = add_posting(fresh_db.owner, "QA Engineer")
    run_alembic(fresh_db.owner_url, "upgrade", "head")
    assert _table_exists(fresh_db)
    with fresh_db.owner.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM core.posting_facts")).scalar_one() == 0
    run_alembic(fresh_db.owner_url, "downgrade", BEFORE_FACTS)
    with fresh_db.owner.connect() as conn:
        ids = [r[0] for r in conn.execute(text("SELECT id FROM core.posting ORDER BY id"))]
    assert ids == [first, second]


def test_table_has_the_agreed_columns_and_nullability(migrated_db: MigratedDb) -> None:
    columns = _columns(migrated_db)
    assert set(columns) == {
        "posting_id",
        "role_family",
        "min_years",
        "seniority",
        "method",
        "evidence",
        "rules_version",
        "classified_at",
    }
    assert columns["posting_id"] == ("bigint", "NO")
    assert columns["role_family"] == ("text", "NO")
    assert columns["min_years"] == ("integer", "YES")
    assert columns["seniority"] == ("text", "NO")
    assert columns["method"] == ("text", "NO")
    assert columns["evidence"] == ("jsonb", "NO")
    assert columns["rules_version"] == ("text", "NO")
    assert columns["classified_at"] == ("timestamp with time zone", "NO")


def test_posting_id_is_the_primary_key_and_points_at_the_posting(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.connect() as conn:
        pk = (
            conn.execute(
                text(
                    "SELECT a.attname FROM pg_index i JOIN pg_attribute a "
                    "ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
                    "WHERE i.indrelid = 'core.posting_facts'::regclass AND i.indisprimary"
                )
            )
            .scalars()
            .all()
        )
        fk = (
            conn.execute(
                text(
                    "SELECT confrelid::regclass::text FROM pg_constraint "
                    "WHERE conrelid = 'core.posting_facts'::regclass AND contype = 'f'"
                )
            )
            .scalars()
            .all()
        )
    assert pk == ["posting_id"]
    assert fk == ["core.posting"]


def test_role_family_and_method_are_indexed(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.connect() as conn:
        defs = " ".join(
            conn.execute(
                text("SELECT indexdef FROM pg_indexes WHERE tablename = 'posting_facts'")
            ).scalars()
        )
    assert "(role_family)" in defs
    assert "(method)" in defs


def test_core_role_can_write_and_api_role_can_only_read(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.connect() as conn:

        def can(role: str, privilege: str) -> bool:
            return bool(
                conn.execute(
                    text("SELECT has_table_privilege(:r, 'core.posting_facts', :p)"),
                    {"r": role, "p": privilege},
                ).scalar_one()
            )

        for privilege in ("SELECT", "INSERT", "UPDATE"):
            assert can("radar_core", privilege), privilege
        assert can("radar_api", "SELECT")
        for privilege in ("INSERT", "UPDATE", "DELETE"):
            assert not can("radar_api", privilege), privilege


def test_a_row_for_a_missing_posting_is_refused(migrated_db: MigratedDb) -> None:
    with pytest.raises(Exception, match="posting_facts"), migrated_db.core.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO core.posting_facts "
                "(posting_id, role_family, seniority, method, evidence, rules_version) "
                "VALUES (999999, 'backend', 'unknown', 'none', '[]'::jsonb, 'rules-1')"
            )
        )


def test_classified_at_defaults_to_now(migrated_db: MigratedDb) -> None:
    posting = add_posting(migrated_db.owner, "Backend Developer")
    with migrated_db.core.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO core.posting_facts "
                "(posting_id, role_family, seniority, method, evidence, rules_version) "
                "VALUES (:p, 'backend', 'unknown', 'none', '[]'::jsonb, 'rules-1')"
            ),
            {"p": posting},
        )
        stamped = conn.execute(
            text("SELECT classified_at IS NOT NULL FROM core.posting_facts")
        ).scalar_one()
    assert stamped is True
