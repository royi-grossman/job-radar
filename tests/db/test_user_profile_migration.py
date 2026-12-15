"""The user profile table: migration up and down, constraints, cascade and grants."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.conftest import MigratedDb, run_alembic

pytestmark = pytest.mark.integration

BEFORE = "0007_cv_embeddings"


def _tables(db: MigratedDb) -> set[str]:
    with db.owner.connect() as conn:
        rows = conn.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'core'")
        )
        return {row[0] for row in rows}


def _scalar(db: MigratedDb, sql: str) -> int:
    with db.owner.connect() as conn:
        return int(conn.execute(text(sql)).scalar_one())


def _owner(db: MigratedDb) -> int:
    return _scalar(db, "SELECT min(id) FROM core.app_user")


def _insert(db: MigratedDb, values: str, *, user: int | None = None) -> None:
    user_id = _owner(db) if user is None else user
    with db.owner.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO core.user_profile "
                "(user_id, target_families, seniority, min_years, max_years) "
                f"VALUES ({user_id}, {values})"
            )
        )


def test_upgrade_creates_an_empty_table_and_downgrade_drops_it(migrated_db: MigratedDb) -> None:
    assert "user_profile" in _tables(migrated_db)
    assert _scalar(migrated_db, "SELECT count(*) FROM core.user_profile") == 0
    run_alembic(migrated_db.owner_url, "downgrade", BEFORE)
    assert "user_profile" not in _tables(migrated_db)
    assert "app_user" in _tables(migrated_db)
    run_alembic(migrated_db.owner_url, "upgrade", "head")
    assert "user_profile" in _tables(migrated_db)
    assert _scalar(migrated_db, "SELECT count(*) FROM core.app_user") == 1


def test_the_table_has_the_documented_columns(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT column_name, is_nullable, data_type FROM information_schema.columns "
                "WHERE table_schema = 'core' AND table_name = 'user_profile'"
            )
        ).all()
    columns = {row[0]: (row[1], row[2]) for row in rows}
    assert set(columns) == {
        "user_id", "target_families", "seniority", "min_years", "max_years", "updated_at",
    }  # fmt: skip
    assert columns["min_years"][0] == "NO"
    assert columns["max_years"][0] == "YES"
    assert columns["updated_at"][0] == "NO"
    assert columns["target_families"][1] == "ARRAY"
    assert columns["seniority"][1] == "ARRAY"


def test_defaults_for_years_and_the_update_time(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO core.user_profile (user_id, target_families, seniority) "
                "SELECT min(id), ARRAY['backend'], ARRAY['senior'] FROM core.app_user"
            )
        )
    with migrated_db.owner.connect() as conn:
        row = conn.execute(
            text("SELECT min_years, max_years, updated_at FROM core.user_profile")
        ).one()
    assert row[0] == 0
    assert row[1] is None
    assert row[2] is not None


@pytest.mark.parametrize(
    "values",
    [
        "ARRAY['backend'], ARRAY['senior'], -1, NULL",
        "ARRAY['backend'], ARRAY['senior'], 0, -1",
        "ARRAY['backend'], ARRAY['senior'], 5, 4",
        "ARRAY['backend'], ARRAY['senior'], NULL, NULL",
    ],
)
def test_bad_rows_are_rejected(migrated_db: MigratedDb, values: str) -> None:
    with pytest.raises(IntegrityError):
        _insert(migrated_db, values)


@pytest.mark.parametrize(
    "values",
    [
        "ARRAY['backend'], ARRAY['senior'], 0, NULL",
        "ARRAY['backend','qa'], ARRAY['mid','senior'], 3, 8",
        "ARRAY['backend'], ARRAY['entry'], 2, 2",
        "ARRAY['backend'], ARRAY['entry'], 0, 0",
    ],
)
def test_good_rows_are_accepted(migrated_db: MigratedDb, values: str) -> None:
    _insert(migrated_db, values)
    assert _scalar(migrated_db, "SELECT count(*) FROM core.user_profile") == 1


def test_one_row_per_user_and_the_user_must_exist(migrated_db: MigratedDb) -> None:
    _insert(migrated_db, "ARRAY['backend'], ARRAY['senior'], 0, NULL")
    with pytest.raises(IntegrityError):
        _insert(migrated_db, "ARRAY['qa'], ARRAY['mid'], 0, NULL")
    with pytest.raises(IntegrityError):
        _insert(migrated_db, "ARRAY['qa'], ARRAY['mid'], 0, NULL", user=999_999)


def test_deleting_the_user_deletes_the_profile(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.begin() as conn:
        other = int(
            conn.execute(
                text("INSERT INTO core.app_user (name) VALUES ('other') RETURNING id")
            ).scalar_one()
        )
    _insert(migrated_db, "ARRAY['backend'], ARRAY['senior'], 0, NULL", user=other)
    assert _scalar(migrated_db, "SELECT count(*) FROM core.user_profile") == 1
    with migrated_db.owner.begin() as conn:
        conn.execute(text("DELETE FROM core.app_user WHERE name = 'other'"))
    assert _scalar(migrated_db, "SELECT count(*) FROM core.user_profile") == 0


def test_the_api_role_reads_and_writes_its_rows(migrated_db: MigratedDb) -> None:
    user = _owner(migrated_db)
    with migrated_db.api.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO core.user_profile (user_id, target_families, seniority) "
                "VALUES (:u, ARRAY['backend'], ARRAY['senior'])"
            ),
            {"u": user},
        )
        conn.execute(text("UPDATE core.user_profile SET min_years = 1"))
        assert conn.execute(text("SELECT count(*) FROM core.user_profile")).scalar_one() == 1
        conn.execute(text("DELETE FROM core.user_profile"))


def test_the_read_only_role_can_read_but_not_write(migrated_db: MigratedDb) -> None:
    with migrated_db.core.connect() as conn:
        conn.execute(text("SELECT * FROM core.user_profile")).all()
    user = _owner(migrated_db)
    _insert(migrated_db, "ARRAY['backend'], ARRAY['senior'], 0, NULL")
    for sql in (
        "INSERT INTO core.user_profile (user_id, target_families, seniority) "
        f"VALUES ({user + 1}, ARRAY['backend'], ARRAY['senior'])",
        "UPDATE core.user_profile SET min_years = 1",
        "DELETE FROM core.user_profile",
        "TRUNCATE core.user_profile",
    ):
        with pytest.raises(DBAPIError) as caught, migrated_db.core.begin() as conn:
            conn.execute(text(sql))
        assert "permission denied" in str(caught.value)


def test_models_and_the_migrated_database_do_not_drift(migrated_db: MigratedDb) -> None:
    run_alembic(migrated_db.owner_url, "check")
