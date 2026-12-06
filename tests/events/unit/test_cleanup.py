"""Cleanup functions against real Postgres, run as radar_core."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.events.api import delete_processed_events, delete_published_outbox
from tests.conftest import MigratedDb


def _outbox(db: MigratedDb, rows: list[str]) -> list[int]:
    """Insert rows with ``published_at`` given as SQL (``NULL`` or ``now() - interval ...``)."""
    with db.owner.begin() as conn:
        return [
            conn.execute(
                text(
                    "INSERT INTO ops.outbox (topic, key, published_at, created_at) "
                    f"VALUES ('lead.ranked', 'k', {published}, now() - interval '30 days') "
                    "RETURNING id"
                )
            ).scalar_one()
            for published in rows
        ]


def _remaining(db: MigratedDb) -> list[int]:
    with db.owner.connect() as conn:
        return [r[0] for r in conn.execute(text("SELECT id FROM ops.outbox ORDER BY id"))]


def test_published_rows_older_than_seven_days_are_deleted_and_others_kept(
    migrated_db: MigratedDb,
) -> None:
    old, recent, unsent = _outbox(
        migrated_db, ["now() - interval '8 days'", "now() - interval '6 days'", "NULL"]
    )
    with Session(migrated_db.core) as session:
        deleted = delete_published_outbox(session)
        assert _remaining(migrated_db) == [old, recent, unsent]  # not committed yet
        session.commit()
    assert deleted == 1
    assert _remaining(migrated_db) == [recent, unsent]


def test_older_than_and_now_are_honoured(migrated_db: MigratedDb) -> None:
    _, second = _outbox(
        migrated_db, ["now() - interval '2 hours'", "now() - interval '10 minutes'"]
    )
    with Session(migrated_db.core) as session:
        assert delete_published_outbox(session, older_than=timedelta(hours=1)) == 1
        session.commit()
    assert _remaining(migrated_db) == [second]

    far_future = datetime.now(UTC) + timedelta(days=30)
    with Session(migrated_db.core) as session:
        assert delete_published_outbox(session, now=far_future) == 1
        session.commit()
    assert _remaining(migrated_db) == []


def test_an_unsent_row_is_never_deleted_whatever_its_age(migrated_db: MigratedDb) -> None:
    (unsent,) = _outbox(migrated_db, ["NULL"])
    with Session(migrated_db.core) as session:
        deleted = delete_published_outbox(
            session, older_than=timedelta(0), now=datetime.now(UTC) + timedelta(days=3650)
        )
        session.commit()
    assert deleted == 0
    assert _remaining(migrated_db) == [unsent]


def test_processed_events_are_deleted_for_one_consumer_only(migrated_db: MigratedDb) -> None:
    with migrated_db.owner.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ops.processed_event (consumer, event_id) VALUES "
                "('classifier-v4', 1), ('classifier-v4', 2), ('classifier-v5', 1), ('scorer-v4', 1)"
            )
        )
    with Session(migrated_db.core) as session:
        assert delete_processed_events(session, "classifier-v4") == 2
        session.commit()
    with migrated_db.owner.connect() as conn:
        left = conn.execute(
            text("SELECT consumer, event_id FROM ops.processed_event ORDER BY 1, 2")
        ).all()
    assert [tuple(r) for r in left] == [("classifier-v5", 1), ("scorer-v4", 1)]


def test_nothing_to_delete_returns_zero(migrated_db: MigratedDb) -> None:
    with Session(migrated_db.core) as session:
        assert delete_processed_events(session, "classifier-v4") == 0
        assert delete_published_outbox(session) == 0
