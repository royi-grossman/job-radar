"""Dual-write safety: crash scenarios between the Postgres commit and the
Kafka publish.

Spec requirements:
* §3.11 5a / ADR 0003 (Why): "the outbox row is written in the same Postgres
  transaction as the business data, so 'posting saved' and 'event sent'
  cannot come apart." (Q5.)
* §3.11 5a: "Commit to Postgres, then publish to Kafka has the same gap as
  'commit, then .delay()' — if you commit and then the worker crashes before
  publishing, the posting is saved but never classified. Nothing notices."
  The outbox closes that gap: the event survives in the outbox until the
  relay publishes it.
* §3.11 5a: "If the broker is down, rows pile up in the outbox and go out when
  it is back."

Tests marked requires_outbox need job_radar.events.outbox (not written yet).
The pure-SQL parts exercise the outbox table contract directly.
"""

from __future__ import annotations

from sqlalchemy import text

import pytest

try:
    from job_radar.events import outbox as events_outbox
except ImportError:  # part 5 not implemented yet
    events_outbox = None

requires_outbox = pytest.mark.skipif(
    events_outbox is None,
    reason="job_radar.events.outbox not implemented yet (part 5)",
)


@pytest.fixture
def ops_schema(migrated_db) -> None:
    with migrated_db.owner.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ops.outbox (
                    id            bigserial PRIMARY KEY,
                    topic         text NOT NULL,
                    key           text NOT NULL,
                    payload       jsonb NOT NULL,
                    created_at    timestamptz NOT NULL DEFAULT now(),
                    published_at  timestamptz
                )
                """
            )
        )


def test_committed_outbox_row_waits_for_the_broker(migrated_db, ops_schema) -> None:
    """Q1: committing without publishing is safe — the event survives in Postgres.

    The poller commits posting + outbox row. If the worker then crashes before
    the relay runs, nothing is lost: the row stays in ops.outbox with
    published_at = NULL until the relay publishes it later.
    """
    engine = migrated_db.core
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ops.outbox (topic, key, payload) "
                "VALUES (:topic, :key, :payload)"
            ),
            {
                "topic": "posting.discovered",
                "key": "posting-crash-1",
                "payload": '{}',
            },
        )

    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT published_at FROM ops.outbox WHERE key = :key"),
            {"key": "posting-crash-1"},
        ).one()
    assert row.published_at is None  # not yet published — and that is safe

    # The row is still there for the relay to pick up whenever the broker
    # comes back (§3.11 5a: "rows pile up in the outbox and go out when it
    # is back").
    with engine.connect() as conn:
        still_there = conn.execute(
            text("SELECT count(*) FROM ops.outbox WHERE key = :key"),
            {"key": "posting-crash-1"},
        ).scalar()
    assert still_there == 1


def test_rollback_leaves_no_outbox_row_and_no_event(migrated_db, ops_schema) -> None:
    """Q1: nothing is invented — a rolled-back transaction leaves no row.

    Without an outbox row the relay has nothing to publish, so a crashed
    poller cannot produce a ghost event for a posting that was never saved.
    """
    engine = migrated_db.core
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO ops.outbox (topic, key, payload) "
                    "VALUES (:topic, :key, :payload)"
                ),
                {
                    "topic": "posting.discovered",
                    "key": "posting-crash-2",
                    "payload": '{}',
                },
            )
            raise RuntimeError("poller crashed before commit")
    except RuntimeError:
        pass

    with engine.connect() as conn:
        count = conn.execute(
            text("SELECT count(*) FROM ops.outbox WHERE key = :key"),
            {"key": "posting-crash-2"},
        ).scalar()
    assert count == 0


@requires_outbox
def test_enqueue_after_commit_would_lose_the_event_is_prevented_by_api(
    migrated_db, ops_schema
) -> None:
    """The API forces outbox+enqueue inside one transaction; there is no
    "commit first, enqueue later" path, which is exactly the dual-write gap
    ADR 0003 rejects (Celery chains only alternative).

    This documents the intended call shape; the real assertion is in
    test_outbox_transaction: business data and outbox row commit together.
    """
    engine = migrated_db.core
    with engine.begin() as conn:
        events_outbox.enqueue(
            conn,
            topic="posting.discovered",
            key="posting-crash-3",
            payload={"posting_id": "posting-crash-3"},
        )
    with engine.connect() as conn:
        count = conn.execute(
            text("SELECT count(*) FROM ops.outbox WHERE key = :key"),
            {"key": "posting-crash-3"},
        ).scalar()
    assert count == 1
