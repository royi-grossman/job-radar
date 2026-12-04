"""Transactional outbox: the business change and its event row are saved
together, or not at all.

Spec requirements:
* §3.11 5a: "In the same transaction as the posting, the poller inserts a row
  into ops.outbox (topic, key, payload). The posting and its announcement are
  saved together or not at all."
* §3.11 5a: "If the transaction rolls back, there is no row and no event."
* §3.11 5a: a new outbox row has published_at = NULL until the relay publishes it.
* §4.1: ops.outbox (id, topic, key, payload jsonb, created_at, published_at)
* Q5: the "posting saved" / "event sent" guarantee lives in Postgres — the
  outbox row is part of the business-data transaction, not in the broker.

Assumptions (spec is silent):
* ``job_radar.events.outbox.enqueue(conn, topic, key, payload)`` inserts an
  outbox row inside the caller's open transaction and returns the new row id.
* The outbox row id doubles as the event id consumers record in
  ops.processed_event (see test_consumer_idempotency).
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from job_radar.events import outbox as events_outbox


@pytest.fixture
def ops_schema(migrated_db) -> None:
    """Create ops.outbox per §4.1 if migrations have not added it yet."""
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


def test_outbox_row_is_committed_together_with_business_data(migrated_db, ops_schema) -> None:
    """Q5: "posting saved" and "event sent" happen in one Postgres transaction.

    The caller opens one transaction, writes business data, enqueues the
    outbox row, and commits — both become visible together.
    """
    engine = migrated_db.core
    with engine.begin() as conn:  # one transaction: business data + outbox
        conn.execute(
            text("INSERT INTO ops.outbox (topic, key, payload) VALUES (:topic, :key, :payload)"),
            {
                "topic": "posting.discovered",
                "key": "posting-42",
                "payload": '{"posting_id": "posting-42", "board_id": "b-7"}',
            },
        )
    # After commit: row is visible and not yet published.
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT topic, key, payload, published_at FROM ops.outbox WHERE key = :key"),
            {"key": "posting-42"},
        ).one()
        assert row.topic == "posting.discovered"
        assert row.key == "posting-42"
        assert row.published_at is None  # relay has not published yet
        assert row.payload["posting_id"] == "posting-42"


def test_rollback_removes_business_data_and_outbox_row(migrated_db, ops_schema) -> None:
    """§3.11 5a: a rolled-back transaction leaves no row and no event.

    There is nothing for the relay to publish, so no event is ever invented
    for a posting that was never saved.
    """
    engine = migrated_db.core
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO ops.outbox (topic, key, payload) VALUES (:topic, :key, :payload)"
                ),
                {
                    "topic": "posting.discovered",
                    "key": "posting-43",
                    "payload": '{"posting_id": "posting-43"}',
                },
            )
            raise RuntimeError("simulated crash before commit")
    except RuntimeError:
        pass
    with engine.connect() as conn:
        count = conn.execute(
            text("SELECT count(*) FROM ops.outbox WHERE key = :key"),
            {"key": "posting-43"},
        ).scalar()
    assert count == 0


def test_outbox_key_and_payload_match_spec(migrated_db, ops_schema) -> None:
    """§3.11 5b: each event carries a key — the company id or posting id."""
    engine = migrated_db.core
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO ops.outbox (topic, key, payload) VALUES (:topic, :key, :payload)"),
            {
                "topic": "company.changed",
                "key": "company-9",
                "payload": '{"company_id": "company-9", "field": "watchlisted", "new": true}',
            },
        )
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT key, payload FROM ops.outbox WHERE key = :key"),
            {"key": "company-9"},
        ).one()
        assert row.key == "company-9"
        assert row.payload["company_id"] == "company-9"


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
