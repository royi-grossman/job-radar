import re
from enum import StrEnum

import pytest
from alembic.util.exc import CommandError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from job_radar.db.models import BoardStatus, BoardTier, RunStatus
from job_radar.feeds.api import Ats
from tests.conftest import MigratedDb, run_alembic

pytestmark = pytest.mark.integration

EXPECTED_TABLES = {
    "core": {
        "company",
        "company_source_row",
        "company_change",
        "ats_board",
        "posting",
        "posting_source_row",
        "posting_facts",
        "app_user",
        "watched_company",
        "watched_posting",
        "golden_label",
        "posting_embedding",
        "profile_embedding",
        "user_profile",
    },
    "ops": {"source_cursor", "source_run", "outbox", "processed_event"},
    "pii": set(),
}


def _tables(db: MigratedDb) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {schema: set() for schema in EXPECTED_TABLES}
    with db.owner.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_schema = ANY(:schemas)"
            ),
            {"schemas": list(EXPECTED_TABLES)},
        )
        for schema, name in rows:
            found[schema].add(name)
    return found


def _schemas(db: MigratedDb) -> set[str]:
    with db.owner.connect() as conn:
        rows = conn.execute(text("SELECT schema_name FROM information_schema.schemata"))
        return {row[0] for row in rows}


def test_upgrade_creates_schemas_and_tables(migrated_db: MigratedDb) -> None:
    assert {"core", "ops", "pii"} <= _schemas(migrated_db)
    assert _tables(migrated_db) == EXPECTED_TABLES


def test_pii_schema_has_no_tables(migrated_db: MigratedDb) -> None:
    assert _tables(migrated_db)["pii"] == set()


def test_downgrade_then_upgrade_again(migrated_db: MigratedDb) -> None:
    run_alembic(migrated_db.owner_url, "downgrade", "base")
    assert not {"core", "ops", "pii"} & _schemas(migrated_db)
    run_alembic(migrated_db.owner_url, "upgrade", "head")
    assert _tables(migrated_db) == EXPECTED_TABLES


def test_models_and_migrated_database_do_not_drift(migrated_db: MigratedDb) -> None:
    # alembic check raises CommandError when autogenerate finds any difference.
    try:
        run_alembic(migrated_db.owner_url, "check")
    except CommandError as exc:  # pragma: no cover - only on drift
        pytest.fail(f"Models and migration differ: {exc}")


def test_every_timestamp_is_timestamptz(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.connect() as conn:
        types = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT data_type FROM information_schema.columns "
                    "WHERE table_schema IN ('core', 'ops') AND data_type LIKE 'timestamp%'"
                )
            )
        }
    assert types == {"timestamp with time zone"}


def _insert_company(db: MigratedDb) -> int:
    with db.owner.begin() as conn:
        return int(
            conn.execute(
                text("INSERT INTO core.company (name) VALUES ('Acme') RETURNING id")
            ).scalar_one()
        )


def _insert_board(db: MigratedDb, company_id: int, **columns: str) -> None:
    values = {"ats": "greenhouse", "token": "acme", "found_by": "test"} | columns
    names = ", ".join(["company_id", *values])
    marks = ", ".join(f":{name}" for name in ["company_id", *values])
    with db.owner.begin() as conn:
        conn.execute(
            text(f"INSERT INTO core.ats_board ({names}) VALUES ({marks})"),
            {"company_id": company_id, **values},
        )


def test_posting_source_row_rejects_duplicate_source_and_external_id(
    migrated_db: MigratedDb,
) -> None:
    sql = text(
        "INSERT INTO core.posting_source_row (source_key, external_id, title, url, payload) "
        "VALUES ('greenhouse', '42', 't', 'https://x', '{}')"
    )
    with migrated_db.owner.begin() as conn:
        conn.execute(sql)
    with pytest.raises(IntegrityError), migrated_db.owner.begin() as conn:
        conn.execute(sql)


def test_ats_board_rejects_duplicate_ats_and_token(migrated_db: MigratedDb) -> None:
    company_id = _insert_company(migrated_db)
    _insert_board(migrated_db, company_id)
    with pytest.raises(IntegrityError):
        _insert_board(migrated_db, company_id)


@pytest.mark.parametrize(
    ("column", "bad_value"),
    [("status", "exploded"), ("tier", "hourly"), ("ats", "workday")],
)
def test_ats_board_check_constraints_reject_unknown_values(
    migrated_db: MigratedDb, column: str, bad_value: str
) -> None:
    company_id = _insert_company(migrated_db)
    with pytest.raises(IntegrityError, match="ck_ats_board"):
        _insert_board(migrated_db, company_id, **{column: bad_value})


def test_ats_board_defaults(migrated_db: MigratedDb) -> None:
    company_id = _insert_company(migrated_db)
    _insert_board(migrated_db, company_id)
    with migrated_db.owner.connect() as conn:
        row = conn.execute(
            text("SELECT tier, status, consecutive_failures, extra FROM core.ats_board")
        ).one()
    assert tuple(row) == ("normal", "pending_review", 0, {})


def test_source_run_check_constraint_rejects_unknown_status(migrated_db: MigratedDb) -> None:
    with (
        pytest.raises(IntegrityError, match="ck_source_run_status"),
        migrated_db.owner.begin() as conn,
    ):
        conn.execute(
            text("INSERT INTO ops.source_run (source_key, status) VALUES ('greenhouse', 'weird')")
        )


@pytest.mark.parametrize(
    ("table", "constraint", "enum"),
    [
        ("core.ats_board", "ck_ats_board_ats", Ats),
        ("core.ats_board", "ck_ats_board_tier", BoardTier),
        ("core.ats_board", "ck_ats_board_status", BoardStatus),
        ("ops.source_run", "ck_source_run_status", RunStatus),
    ],
)
def test_check_constraint_values_match_the_enum(
    migrated_db: MigratedDb, table: str, constraint: str, enum: type[StrEnum]
) -> None:
    with migrated_db.owner.connect() as conn:
        definition = conn.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid = CAST(:table AS regclass) AND conname = :name"
            ),
            {"table": table, "name": constraint},
        ).scalar_one()
    allowed = set(re.findall(r"'([^']*)'", definition))
    assert allowed == {member.value for member in enum}
