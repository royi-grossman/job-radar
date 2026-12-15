"""Migration `0002_events_outbox` schema/no-drift/grants (no-drift pattern).

The events migration `0002_events_outbox` runs after the first migration and reserves
its table names; `EXPECTED_TABLES` lists them.

Schema comes from migrations; tests never create tables. The checks of the first
migration are not duplicated; only the events additions are verified.
"""

from __future__ import annotations

from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import text

from tests.conftest import MigratedDb, run_alembic

EVENTS_MIGRATION = "0002_events_outbox"
FIRST_MIGRATION = "0001"

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = ROOT / "src" / "job_radar" / "db" / "migrations"

# First migration, events migration `0002_events_outbox` and posting facts `0003_posting_facts`.
EXPECTED_TABLES: dict[str, set[str]] = {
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

TIMESTAMPTZ = "timestamp with time zone"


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
            found[str(schema)].add(str(name))
    return found


def _schemas(db: MigratedDb) -> set[str]:
    with db.owner.connect() as conn:
        return {
            str(row[0])
            for row in conn.execute(text("SELECT schema_name FROM information_schema.schemata"))
        }


def _column(db: MigratedDb, schema: str, table: str, column: str) -> dict[str, str | None]:
    with db.owner.connect() as conn:
        row = (
            conn.execute(
                text(
                    "SELECT data_type, is_nullable, column_default, is_identity "
                    "FROM information_schema.columns "
                    "WHERE table_schema = :schema AND table_name = :table AND column_name = :column"
                ),
                {"schema": schema, "table": table, "column": column},
            )
            .mappings()
            .one()
        )
    result: dict[str, str | None] = {}
    for key, value in row.items():
        result[str(key)] = None if value is None else str(value)
    return result


def _primary_key(db: MigratedDb, schema: str, table: str) -> list[str]:
    with db.owner.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT kcu.column_name FROM information_schema.table_constraints tc "
                "JOIN information_schema.key_column_usage kcu "
                "  ON tc.constraint_name = kcu.constraint_name "
                "AND tc.table_schema = kcu.table_schema "
                "WHERE tc.constraint_type = 'PRIMARY KEY' "
                "AND tc.table_schema = :schema AND tc.table_name = :table "
                "ORDER BY kcu.ordinal_position"
            ),
            {"schema": schema, "table": table},
        )
        return [str(row[0]) for row in rows]


def test_events_migration_is_named_0002_events_outbox_and_runs_after_task04() -> None:
    script = ScriptDirectory(str(MIGRATIONS_DIR))
    revisions = {revision.revision: revision for revision in script.walk_revisions()}
    assert EVENTS_MIGRATION in revisions, "migration 0002_events_outbox must exist"
    assert FIRST_MIGRATION in revisions, "first migration 0001_first_schema must exist"
    # events migration added AFTER the first migration.
    assert revisions[EVENTS_MIGRATION].down_revision == FIRST_MIGRATION


def test_migration_creates_ops_outbox_and_ops_processed_event(migrated_db: MigratedDb) -> None:
    assert {"core", "ops", "pii"} <= _schemas(migrated_db)
    assert _tables(migrated_db) == EXPECTED_TABLES
    ops_tables = _tables(migrated_db)["ops"]
    assert "outbox" in ops_tables
    assert "processed_event" in ops_tables


def test_expected_tables_include_outbox_and_processed_event() -> None:
    assert "outbox" in EXPECTED_TABLES["ops"]
    assert "processed_event" in EXPECTED_TABLES["ops"]


def test_ops_outbox_columns_types_and_defaults(migrated_db: MigratedDb) -> None:
    id_col = _column(migrated_db, "ops", "outbox", "id")
    assert id_col["data_type"] == "bigint"
    assert id_col["is_nullable"] == "NO"
    # id assigned by Postgres (identity or sequence default); event_id == id.
    assert id_col["is_identity"] == "YES" or "nextval" in str(id_col["column_default"] or "")

    topic = _column(migrated_db, "ops", "outbox", "topic")
    assert topic["data_type"] == "text"
    assert topic["is_nullable"] == "NO"

    key = _column(migrated_db, "ops", "outbox", "key")
    assert key["is_nullable"] == "NO"  # every event carries a key (company or posting id)

    payload = _column(migrated_db, "ops", "outbox", "payload")
    assert payload["data_type"] == "jsonb"  # payload jsonb
    assert payload["is_nullable"] == "NO"

    created_at = _column(migrated_db, "ops", "outbox", "created_at")
    assert created_at["data_type"] == TIMESTAMPTZ
    assert created_at["is_nullable"] == "NO"

    published_at = _column(migrated_db, "ops", "outbox", "published_at")
    assert published_at["data_type"] == TIMESTAMPTZ
    assert published_at["is_nullable"] == "YES"  # nullable until relay marks it


def test_ops_processed_event_columns_pk_and_defaults(migrated_db: MigratedDb) -> None:
    consumer = _column(migrated_db, "ops", "processed_event", "consumer")
    assert consumer["data_type"] == "text"  # consumer text
    assert consumer["is_nullable"] == "NO"

    event_id = _column(migrated_db, "ops", "processed_event", "event_id")
    assert event_id["data_type"] == "bigint"  # matches ops.outbox.id (bigint)
    assert event_id["is_nullable"] == "NO"
    outbox_id = _column(migrated_db, "ops", "outbox", "id")
    assert event_id["data_type"] == outbox_id["data_type"]

    at = _column(migrated_db, "ops", "processed_event", "at")
    assert at["data_type"] == TIMESTAMPTZ  # timestamptz
    assert at["is_nullable"] == "NO"
    assert "now" in str(at["column_default"] or "").lower()  # default now()

    assert _primary_key(migrated_db, "ops", "processed_event") == ["consumer", "event_id"]


def test_no_drift_alembic_check(migrated_db: MigratedDb) -> None:
    # alembic check raises CommandError on any model/migration drift; must not raise.
    run_alembic(migrated_db.owner_url, "check")


def test_app_core_role_can_use_events_tables(migrated_db: MigratedDb) -> None:
    # grants allow app role (radar_core in app_core); relay + consumers run as app_core.
    with migrated_db.core.begin() as conn:
        outbox_id = int(
            conn.execute(
                text(
                    "INSERT INTO ops.outbox (topic, key, payload) "
                    "VALUES ('posting.discovered', '1', CAST('{}' AS jsonb)) RETURNING id"
                )
            ).scalar_one()
        )
        conn.execute(
            text(
                "SELECT id, topic, key, payload, created_at, published_at "
                "FROM ops.outbox WHERE id = :id"
            ),
            {"id": outbox_id},
        ).one()
        conn.execute(
            text(
                "INSERT INTO ops.processed_event (consumer, event_id) "
                "VALUES ('classifier', :event_id) "
                "ON CONFLICT DO NOTHING"
            ),
            {"event_id": outbox_id},
        )
        conn.execute(text("SELECT consumer, event_id, at FROM ops.processed_event")).all()


def test_at_defaults_to_now_and_insert_conflict_does_not_error(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.begin() as conn:
        event_id = int(
            conn.execute(
                text(
                    "INSERT INTO ops.outbox (topic, key, payload) "
                    "VALUES ('source.run', 'k', '{}'::jsonb) RETURNING id"
                )
            ).scalar_one()
        )
    insert = text(
        "INSERT INTO ops.processed_event (consumer, event_id) "
        "VALUES (:consumer, :event_id) ON CONFLICT DO NOTHING"
    )
    with migrated_db.owner.begin() as conn:
        conn.execute(insert, {"consumer": "classifier", "event_id": event_id})
    # second insert on PK (consumer, event_id) -> ON CONFLICT DO NOTHING, no error; no retention.
    with migrated_db.owner.begin() as conn:
        conn.execute(insert, {"consumer": "classifier", "event_id": event_id})
    with migrated_db.owner.connect() as conn:
        count = int(
            conn.execute(
                text(
                    "SELECT count(*) FROM ops.processed_event "
                    "WHERE consumer='classifier' AND event_id=:e"
                ),
                {"e": event_id},
            ).scalar_one()
        )
        at_set = bool(
            conn.execute(
                text(
                    "SELECT at IS NOT NULL FROM ops.processed_event "
                    "WHERE consumer='classifier' AND event_id=:e"
                ),
                {"e": event_id},
            ).scalar_one()
        )
    assert count == 1  # conflict does not duplicate; nothing purges (no retention)
    assert at_set is True  # at default now()
