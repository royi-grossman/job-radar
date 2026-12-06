"""Acceptance criteria 38-39: cleanup functions (database only)."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.events.api import Topic, delete_processed_events, delete_published_outbox
from tests.conftest import MigratedDb
from tests.events.acceptance.support import enqueue_commit, scalar

pytestmark = pytest.mark.integration


def _remaining_outbox_ids(db: MigratedDb) -> list[int]:
    with db.owner.connect() as conn:
        return [int(r[0]) for r in conn.execute(text("SELECT id FROM ops.outbox ORDER BY id"))]


def test_ac38_deletes_only_rows_published_more_than_seven_days_ago(migrated_db: MigratedDb) -> None:
    core = migrated_db.core
    old = enqueue_commit(core, Topic.POSTING_DISCOVERED, "1", {"posting_id": 1})
    recent = enqueue_commit(core, Topic.POSTING_DISCOVERED, "2", {"posting_id": 2})
    unsent = enqueue_commit(core, Topic.POSTING_DISCOVERED, "3", {"posting_id": 3})
    with migrated_db.owner.begin() as conn:
        conn.execute(
            text("UPDATE ops.outbox SET published_at = now() - interval '8 days' WHERE id = :i"),
            {"i": old},
        )
        conn.execute(
            text("UPDATE ops.outbox SET published_at = now() - interval '6 days' WHERE id = :i"),
            {"i": recent},
        )
        conn.execute(
            text("UPDATE ops.outbox SET created_at = now() - interval '30 days' WHERE id = :i"),
            {"i": unsent},
        )

    with Session(core) as session:
        deleted = delete_published_outbox(session)
        # It runs on the caller's session and does not commit.
        assert _remaining_outbox_ids(migrated_db) == [old, recent, unsent]
        session.commit()

    assert deleted == 1
    assert _remaining_outbox_ids(migrated_db) == [recent, unsent]


def test_ac38_it_does_not_commit_so_a_rollback_restores_the_rows(migrated_db: MigratedDb) -> None:
    old = enqueue_commit(migrated_db.core, Topic.POSTING_DISCOVERED, "1", {"posting_id": 1})
    with migrated_db.owner.begin() as conn:
        conn.execute(
            text("UPDATE ops.outbox SET published_at = now() - interval '9 days' WHERE id = :i"),
            {"i": old},
        )

    with Session(migrated_db.core) as session:
        assert delete_published_outbox(session) == 1
        session.rollback()

    assert _remaining_outbox_ids(migrated_db) == [old]


def test_ac38_older_than_and_now_are_honoured(migrated_db: MigratedDb) -> None:
    core = migrated_db.core
    now = datetime(2030, 6, 1, 12, 0, tzinfo=UTC)
    older_than = timedelta(hours=1)
    ids = {
        name: enqueue_commit(core, Topic.POSTING_DISCOVERED, name, {"posting_id": i})
        for i, name in enumerate(["two_hours", "thirty_minutes", "exactly_one_hour"])
    }
    unsent = enqueue_commit(core, Topic.POSTING_DISCOVERED, "unsent", {"posting_id": 9})
    published_at = {
        "two_hours": now - timedelta(hours=2),
        "thirty_minutes": now - timedelta(minutes=30),
        "exactly_one_hour": now - older_than,
    }
    with migrated_db.owner.begin() as conn:
        for name, when in published_at.items():
            conn.execute(
                text("UPDATE ops.outbox SET published_at = :t WHERE id = :i"),
                {"t": when, "i": ids[name]},
            )

    with Session(core) as session:
        deleted = delete_published_outbox(session, older_than=older_than, now=now)
        session.commit()

    assert deleted == 1
    assert _remaining_outbox_ids(migrated_db) == sorted(
        [ids["thirty_minutes"], ids["exactly_one_hour"], unsent]
    )


def test_ac38_an_unsent_row_is_never_deleted_whatever_its_age(migrated_db: MigratedDb) -> None:
    unsent = enqueue_commit(migrated_db.core, Topic.POSTING_DISCOVERED, "1", {"posting_id": 1})
    with migrated_db.owner.begin() as conn:
        conn.execute(text("UPDATE ops.outbox SET created_at = now() - interval '400 days'"))

    with Session(migrated_db.core) as session:
        deleted = delete_published_outbox(session, older_than=timedelta(0))
        session.commit()

    assert deleted == 0
    assert _remaining_outbox_ids(migrated_db) == [unsent]


def test_ac39_delete_processed_events_removes_only_that_consumers_rows(
    migrated_db: MigratedDb,
) -> None:
    rows = [
        ("classifier-v4", 1),
        ("classifier-v4", 2),
        ("classifier-v4", 3),
        ("classifier-v5", 1),
        ("classifier-v40", 1),
        ("xclassifier-v4", 1),
        ("classifier-v3", 1),
    ]
    with migrated_db.core.begin() as conn:
        for consumer, event_id in rows:
            conn.execute(
                text("INSERT INTO ops.processed_event (consumer, event_id) VALUES (:c, :e)"),
                {"c": consumer, "e": event_id},
            )

    with Session(migrated_db.core) as session:
        deleted = delete_processed_events(session, "classifier-v4")
        assert scalar(migrated_db.owner, "SELECT count(*) FROM ops.processed_event") == 7
        session.commit()

    assert deleted == 3
    with migrated_db.owner.connect() as conn:
        left = {
            (r.consumer, int(r.event_id))
            for r in conn.execute(text("SELECT consumer, event_id FROM ops.processed_event"))
        }
    assert left == {
        ("classifier-v5", 1),
        ("classifier-v40", 1),
        ("xclassifier-v4", 1),
        ("classifier-v3", 1),
    }


def test_ac39_deleting_a_consumer_with_no_rows_returns_zero(migrated_db: MigratedDb) -> None:
    with Session(migrated_db.core) as session:
        assert delete_processed_events(session, "nobody-v1") == 0
