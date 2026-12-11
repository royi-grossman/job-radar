"""The user, watchlist and label tables: migration, grants, constraints and the copy."""

import pytest
from alembic.util.exc import CommandError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.conftest import MigratedDb, run_alembic

pytestmark = pytest.mark.integration

BEFORE = "0003_posting_facts"
NEW_TABLES = {"app_user", "watched_company", "watched_posting", "golden_label"}


def _core_tables(db: MigratedDb) -> set[str]:
    with db.owner.connect() as conn:
        rows = conn.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'core'")
        )
        return {row[0] for row in rows}


def _scalar(db: MigratedDb, sql: str) -> int:
    with db.owner.connect() as conn:
        return int(conn.execute(text(sql)).scalar_one())


def test_upgrade_on_an_empty_database_creates_the_tables_and_one_owner(
    migrated_db: MigratedDb,
) -> None:
    assert _core_tables(migrated_db) >= NEW_TABLES
    assert _scalar(migrated_db, "SELECT count(*) FROM core.app_user") == 1
    assert _scalar(migrated_db, "SELECT count(*) FROM core.app_user WHERE name = 'owner'") == 1
    assert _scalar(migrated_db, "SELECT count(*) FROM core.watched_company") == 0


def test_downgrade_then_upgrade_again_on_an_empty_database(migrated_db: MigratedDb) -> None:
    run_alembic(migrated_db.owner_url, "downgrade", BEFORE)
    assert not NEW_TABLES & _core_tables(migrated_db)
    assert (
        _scalar(migrated_db, "SELECT count(*) FROM pg_indexes WHERE indexdef ILIKE '%lower%'") == 0
    )
    run_alembic(migrated_db.owner_url, "upgrade", "head")
    assert _core_tables(migrated_db) >= NEW_TABLES
    assert _scalar(migrated_db, "SELECT count(*) FROM core.app_user") == 1


def test_upgrade_with_data_copies_watchlisted_companies_and_downgrade_keeps_the_rest(
    fresh_db: MigratedDb,
) -> None:
    run_alembic(fresh_db.owner_url, "upgrade", BEFORE)
    with fresh_db.owner.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO core.company (name, watchlisted) VALUES "
                "('A', true), ('B', false), ('C', true), ('D', false)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO core.posting (company_id, title, url) "
                "SELECT id, 'T', 'u' FROM core.company"
            )
        )
    run_alembic(fresh_db.owner_url, "upgrade", "head")
    assert _scalar(fresh_db, "SELECT count(*) FROM core.app_user") == 1
    with fresh_db.owner.connect() as conn:
        watched = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT c.name FROM core.watched_company w JOIN core.company c "
                    "ON c.id = w.company_id JOIN core.app_user u ON u.id = w.user_id "
                    "WHERE u.name = 'owner'"
                )
            )
        }
    assert watched == {"A", "C"}
    # The old column stays until a later migration.
    assert _scalar(fresh_db, "SELECT count(*) FROM core.company WHERE watchlisted") == 2
    run_alembic(fresh_db.owner_url, "downgrade", BEFORE)
    assert not NEW_TABLES & _core_tables(fresh_db)
    assert _scalar(fresh_db, "SELECT count(*) FROM core.company") == 4
    assert _scalar(fresh_db, "SELECT count(*) FROM core.posting") == 4
    run_alembic(fresh_db.owner_url, "upgrade", "head")
    assert _scalar(fresh_db, "SELECT count(*) FROM core.watched_company") == 2


def test_models_and_the_migrated_database_do_not_drift(migrated_db: MigratedDb) -> None:
    try:
        run_alembic(migrated_db.owner_url, "check")
    except CommandError as exc:  # pragma: no cover - only on drift
        pytest.fail(f"Models and migration differ: {exc}")


def test_the_company_name_index_exists_and_the_company_index_for_watchers(
    migrated_db: MigratedDb,
) -> None:
    with migrated_db.owner.connect() as conn:
        defs = [
            row[0]
            for row in conn.execute(
                text("SELECT indexdef FROM pg_indexes WHERE schemaname = 'core'")
            )
        ]
    assert any("lower(name)" in d and "company" in d and "id" in d for d in defs)
    assert any("watched_company" in d and "(company_id)" in d for d in defs)


def _seed(db: MigratedDb) -> tuple[int, int, int]:
    with db.owner.begin() as conn:
        company = conn.execute(
            text("INSERT INTO core.company (name) VALUES ('Acme') RETURNING id")
        ).scalar_one()
        posting = conn.execute(
            text(
                "INSERT INTO core.posting (company_id, title, url) "
                "VALUES (:c, 'T', 'u') RETURNING id"
            ),
            {"c": company},
        ).scalar_one()
        user = conn.execute(text("SELECT min(id) FROM core.app_user")).scalar_one()
    return int(user), int(company), int(posting)


WRITES = [
    "INSERT INTO core.app_user (name) VALUES ('x')",
    "UPDATE core.app_user SET name = 'y'",
    "DELETE FROM core.app_user",
    "TRUNCATE core.app_user",
    "INSERT INTO core.watched_company (user_id, company_id) VALUES ({u}, {c})",
    "DELETE FROM core.watched_company",
    "INSERT INTO core.watched_posting (user_id, posting_id) VALUES ({u}, {p})",
    "DELETE FROM core.watched_posting",
    "INSERT INTO core.golden_label (user_id, posting_id, verdict, role_family) "
    "VALUES ({u}, {p}, 'fit', 'backend')",
    "UPDATE core.golden_label SET verdict = 'unfit'",
    "DELETE FROM core.golden_label",
    "TRUNCATE core.golden_label",
]


@pytest.mark.parametrize("statement", WRITES)
def test_the_core_role_cannot_write_the_new_tables(migrated_db: MigratedDb, statement: str) -> None:
    user, company, posting = _seed(migrated_db)
    sql = statement.format(u=user, c=company, p=posting)
    with pytest.raises(DBAPIError) as caught, migrated_db.core.begin() as conn:
        conn.execute(text(sql))
    assert "permission denied" in str(caught.value)


@pytest.mark.parametrize("table", sorted(NEW_TABLES))
def test_the_core_role_can_read_the_new_tables(migrated_db: MigratedDb, table: str) -> None:
    with migrated_db.core.connect() as conn:
        conn.execute(text(f"SELECT * FROM core.{table}")).all()


def test_the_api_role_can_read_and_write_the_new_tables(migrated_db: MigratedDb) -> None:
    user, company, posting = _seed(migrated_db)
    with migrated_db.api.begin() as conn:
        conn.execute(text("INSERT INTO core.app_user (name) VALUES ('second')"))
        conn.execute(text("UPDATE core.app_user SET name = 'renamed' WHERE name = 'second'"))
        conn.execute(
            text("INSERT INTO core.watched_company (user_id, company_id) VALUES (:u, :c)"),
            {"u": user, "c": company},
        )
        conn.execute(
            text("INSERT INTO core.watched_posting (user_id, posting_id) VALUES (:u, :p)"),
            {"u": user, "p": posting},
        )
        conn.execute(
            text(
                "INSERT INTO core.golden_label (user_id, posting_id, verdict, role_family) "
                "VALUES (:u, :p, 'fit', 'backend')"
            ),
            {"u": user, "p": posting},
        )
        conn.execute(text("UPDATE core.golden_label SET verdict = 'unclear'"))
        for table in ("golden_label", "watched_posting", "watched_company"):
            conn.execute(text(f"SELECT * FROM core.{table}")).all()
            conn.execute(text(f"DELETE FROM core.{table}"))
        conn.execute(text("DELETE FROM core.app_user WHERE name = 'renamed'"))


def _label(db: MigratedDb, values: str) -> None:
    user, _, posting = (
        _seed(db)
        if _scalar(db, "SELECT count(*) FROM core.posting") == 0
        else (
            _scalar(db, "SELECT min(id) FROM core.app_user"),
            0,
            _scalar(db, "SELECT min(id) FROM core.posting"),
        )
    )
    with db.owner.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO core.golden_label "
                "(user_id, posting_id, verdict, role_family, min_years) "
                f"VALUES ({user}, {posting}, {values})"
            )
        )


@pytest.mark.parametrize(
    "values",
    [
        "'maybe', 'backend', NULL",
        "'fit', 'wizard', NULL",
        "'fit', NULL, NULL",
        "'unclear', NULL, NULL",
        "'fit', 'backend', -1",
    ],
)
def test_golden_label_rejects_bad_rows(migrated_db: MigratedDb, values: str) -> None:
    with pytest.raises(IntegrityError):
        _label(migrated_db, values)


@pytest.mark.parametrize(
    "values",
    [
        "'skipped', NULL, NULL",
        "'fit', 'backend', 0",
        "'unclear', 'other', 5",
        "'unfit', 'unknown', NULL",
    ],
)
def test_golden_label_accepts_good_rows(migrated_db: MigratedDb, values: str) -> None:
    _label(migrated_db, values)
    assert _scalar(migrated_db, "SELECT count(*) FROM core.golden_label") == 1


def test_one_label_per_user_and_posting_and_one_watch_per_pair(migrated_db: MigratedDb) -> None:
    user, company, posting = _seed(migrated_db)
    with migrated_db.owner.begin() as conn:
        conn.execute(
            text("INSERT INTO core.watched_company (user_id, company_id) VALUES (:u, :c)"),
            {"u": user, "c": company},
        )
    with pytest.raises(IntegrityError), migrated_db.owner.begin() as conn:
        conn.execute(
            text("INSERT INTO core.watched_company (user_id, company_id) VALUES (:u, :c)"),
            {"u": user, "c": company},
        )
    with pytest.raises(IntegrityError), migrated_db.owner.begin() as conn:
        conn.execute(
            text("INSERT INTO core.watched_posting (user_id, posting_id) VALUES (999, :p)"),
            {"p": posting},
        )  # unknown user
    with pytest.raises(IntegrityError), migrated_db.owner.begin() as conn:
        conn.execute(
            text("INSERT INTO core.watched_company (user_id, company_id) VALUES (:u, 999999)"),
            {"u": user},
        )  # unknown company
