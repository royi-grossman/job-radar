"""The embedding tables: migration, constraints, grants and cascade."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from job_radar.embed.api import DIMENSIONS
from tests.api.support import Seed
from tests.conftest import MigratedDb, run_alembic
from tests.embed.support import (
    axis,
    count,
    put_posting_embedding,
    put_profile_embedding,
    vector_literal,
)

pytestmark = pytest.mark.integration

BEFORE = "0006_outbox_trace_context"
TABLES = {"posting_embedding", "profile_embedding"}


def _tables(db: MigratedDb) -> set[str]:
    with db.owner.connect() as conn:
        rows = conn.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'core'")
        )
        return {row[0] for row in rows}


def _has_extension(db: MigratedDb) -> bool:
    with db.owner.connect() as conn:
        return bool(
            conn.execute(
                text("SELECT count(*) FROM pg_extension WHERE extname = 'vector'")
            ).scalar_one()
        )


def _columns(db: MigratedDb, table: str) -> set[str]:
    with db.owner.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'core' AND table_name = :t"
            ),
            {"t": table},
        )
        return {row[0] for row in rows}


def test_upgrade_creates_the_tables_and_the_extension(migrated_db: MigratedDb) -> None:
    assert _tables(migrated_db) >= TABLES
    assert _has_extension(migrated_db)
    assert _columns(migrated_db, "posting_embedding") >= {
        "posting_id", "model", "embedding", "content_hash", "embedded_at"
    }  # fmt: skip
    assert _columns(migrated_db, "profile_embedding") >= {
        "user_id", "model", "embedding", "content_hash", "embedded_at"
    }  # fmt: skip


def test_downgrade_drops_the_tables_keeps_the_extension_and_upgrades_again(
    migrated_db: MigratedDb,
) -> None:
    run_alembic(migrated_db.owner_url, "downgrade", BEFORE)
    assert not TABLES & _tables(migrated_db)
    assert _has_extension(migrated_db)
    run_alembic(migrated_db.owner_url, "upgrade", "head")
    assert _tables(migrated_db) >= TABLES


def test_the_vector_has_384_dimensions(migrated_db: MigratedDb) -> None:
    seed = Seed(migrated_db.owner)
    pid = seed.posting(seed.company("Acme"))
    with pytest.raises(DBAPIError):
        put_posting_embedding(migrated_db.owner, pid, [1.0, 0.0, 0.0])
    put_posting_embedding(migrated_db.owner, pid, axis())
    assert len(axis()) == DIMENSIONS


def test_one_row_per_posting_and_model_and_per_user_and_model(migrated_db: MigratedDb) -> None:
    seed = Seed(migrated_db.owner)
    pid = seed.posting(seed.company("Acme"))
    user = seed.owner_user()
    put_posting_embedding(migrated_db.owner, pid, axis())
    put_posting_embedding(migrated_db.owner, pid, axis(), model="other")
    with pytest.raises(IntegrityError):
        put_posting_embedding(migrated_db.owner, pid, axis())
    put_profile_embedding(migrated_db.owner, user, axis())
    put_profile_embedding(migrated_db.owner, user, axis(), model="other")
    with pytest.raises(IntegrityError):
        put_profile_embedding(migrated_db.owner, user, axis())


def test_foreign_keys_reject_unknown_ids(migrated_db: MigratedDb) -> None:
    with pytest.raises(IntegrityError):
        put_posting_embedding(migrated_db.owner, 999_999, axis())
    with pytest.raises(IntegrityError):
        put_profile_embedding(migrated_db.owner, 999_999, axis())


def test_deleting_a_posting_removes_its_embeddings(migrated_db: MigratedDb) -> None:
    seed = Seed(migrated_db.owner)
    pid = seed.posting(seed.company("Acme"))
    put_posting_embedding(migrated_db.owner, pid, axis())
    put_posting_embedding(migrated_db.owner, pid, axis(), model="other")
    seed.run("DELETE FROM core.posting WHERE id = :p", p=pid)
    assert count(migrated_db.owner, "posting_embedding") == 0


def test_core_reads_and_writes_and_api_only_reads(migrated_db: MigratedDb) -> None:
    seed = Seed(migrated_db.owner)
    pid = seed.posting(seed.company("Acme"))
    user = seed.owner_user()
    insert_posting = text(
        "INSERT INTO core.posting_embedding (posting_id, model, embedding, content_hash, "
        "embedded_at) VALUES (:p, 'm', CAST(:v AS vector), 'h', now())"
    )
    params = {"p": pid, "v": vector_literal(axis())}
    with migrated_db.core.begin() as conn:
        conn.execute(insert_posting, params)
        conn.execute(
            text(
                "INSERT INTO core.profile_embedding (user_id, model, embedding, content_hash, "
                "embedded_at) VALUES (:u, 'm', CAST(:v AS vector), 'h', now())"
            ),
            {"u": user, "v": vector_literal(axis())},
        )
        conn.execute(text("UPDATE core.posting_embedding SET content_hash = 'h2'"))
        conn.execute(text("UPDATE core.profile_embedding SET content_hash = 'h2'"))
    with migrated_db.api.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM core.posting_embedding")).scalar_one() == 1
        assert conn.execute(text("SELECT count(*) FROM core.profile_embedding")).scalar_one() == 1
    for statement in (
        "INSERT INTO core.posting_embedding (posting_id, model, embedding, content_hash, "
        "embedded_at) VALUES (1, 'x', CAST(:v AS vector), 'h', now())",
        "UPDATE core.posting_embedding SET content_hash = 'z'",
        "DELETE FROM core.posting_embedding",
        "INSERT INTO core.profile_embedding (user_id, model, embedding, content_hash, "
        "embedded_at) VALUES (1, 'x', CAST(:v AS vector), 'h', now())",
        "UPDATE core.profile_embedding SET content_hash = 'z'",
        "DELETE FROM core.profile_embedding",
    ):
        with pytest.raises(DBAPIError), migrated_db.api.begin() as conn:
            conn.execute(text(statement), {"v": vector_literal(axis())})
