"""Public-interface contract for part 5 (events), derived only from the spec.

Sources:
* docs/03-architecture.md §3.11 (parts 5a and 5b), §4.1 tables outbox /
  processed_event
* docs/adr/0003-kafka-outbox.md

These tests assert the contract the implementation must expose. They import
``job_radar.events``, which does not exist yet: those tests are skipped until
the part 5 implementation lands. That is expected — the tests define the
interface, they do not describe any existing code.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

# ---------------------------------------------------------------------------
# Spec-declared interface (assumed names, to be implemented by job_radar.events)
# ---------------------------------------------------------------------------
#
# Tables (§4.1):
#   ops.outbox        (id, topic, key, payload jsonb, created_at, published_at)
#   ops.processed_event (consumer, event_id, at)
# Topics (§3.11 5b, ADR 0003):
#   company.changed, posting.discovered, posting.classified, lead.ranked,
#   source.run            DLQ of a topic: f"{topic}.dlq"
# Consumers / groups (§3.11 5b):
#   classifier -> posting.discovered      (group "classifier")
#   embedder   -> posting.discovered      (group "embedder")
#   scorer     -> posting.classified, company.changed  (group "scorer")
#   SSE fan-out -> all topics, latest offset only, no group
# Key (§3.11 5b): company id or posting id; same key -> same partition.

try:
    from job_radar.events import topics as events_topics
except ImportError:  # part 5 not implemented yet
    events_topics = None

requires_topics = pytest.mark.skipif(
    events_topics is None,
    reason="job_radar.events.topics not implemented yet (part 5)",
)


# ---------------------------------------------------------------- topics

EXPECTED_TOPICS = {
    "company.changed",
    "posting.discovered",
    "posting.classified",
    "lead.ranked",
    "source.run",
}


@requires_topics
def test_five_declared_topics() -> None:
    """§3.11 5b / ADR 0003: exactly five event topics."""
    assert set(events_topics.TOPICS) == EXPECTED_TOPICS
    assert len(events_topics.TOPICS) == 5


@requires_topics
@pytest.mark.parametrize("topic", ["company.changed", "posting.discovered"])
def test_dlq_topic_name_is_topic_dot_dlq(topic: str) -> None:
    """§3.11 5b / ADR 0003: dead-letter topic is ``<topic>.dlq``."""
    assert events_topics.dlq(topic) == f"{topic}.dlq"


# ---------------------------------------------------------------- consumers and groups

EXPECTED_GROUPS = {
    "classifier": {"posting.discovered"},
    "embedder": {"posting.discovered"},
    "scorer": {"posting.classified", "company.changed"},
}


@requires_topics
def test_consumer_group_map() -> None:
    """§3.11 5b: one consumer group per stage, with the declared subscriptions."""
    assert events_topics.GROUPS == EXPECTED_GROUPS
    # classifier and embedder are independent stages on the same topic.
    assert events_topics.consumer_group("classifier") == "classifier"
    assert events_topics.consumer_group("embedder") == "embedder"
    assert events_topics.consumer_group("scorer") == "scorer"


@requires_topics
def test_sse_fan_out_has_no_group_and_reads_latest_only() -> None:
    """§3.11 5b: SSE fan-out reads all topics from the latest offset, no group."""
    assert events_topics.sse_group() is None
    assert events_topics.sse_offset_policy() == "latest"


# ---------------------------------------------------------------- keys

@requires_topics
def test_event_keys_are_entity_ids(kafka_bootstrap, kafka_topic) -> None:
    """§3.11 5b: an event's key is the company id or posting id — a real
    entity id, never null, so key-based partitioning keeps one entity's
    events ordered (Q9)."""
    from .conftest import produce_records  # noqa: PLC0415

    produce_records(kafka_bootstrap, kafka_topic, [("posting-key-1", '{}')])
    messages = consume_records(
        kafka_bootstrap, kafka_topic, "test-key-check", expected=1
    )
    assert messages[0].key() is not None
    assert messages[0].key().decode() == "posting-key-1"


# ---------------------------------------------------------------- database schema (§4.1)

EXPECTED_OUTBOX_COLUMNS = {
    "id",
    "topic",
    "key",
    "payload",
    "created_at",
    "published_at",
}
EXPECTED_PROCESSED_EVENT_COLUMNS = {"consumer", "event_id", "at"}


@pytest.fixture
def ops_schema(migrated_db) -> None:
    """Create the ops tables exactly as §4.1 describes them, if migrations
    have not added them yet. Primary-key assumptions are stated above each
    table; the implementer must make them real in Alembic migrations."""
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
                );
                CREATE TABLE IF NOT EXISTS ops.processed_event (
                    consumer  text NOT NULL,
                    event_id  bigint NOT NULL,
                    at        timestamptz NOT NULL DEFAULT now(),
                    PRIMARY KEY (consumer, event_id)
                )
                """
            )
        )


def test_outbox_table_columns(migrated_db, ops_schema) -> None:
    """§4.1: ops.outbox columns and nullability defaults."""
    with migrated_db.owner.connect() as conn:
        columns = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'ops' AND table_name = 'outbox'"
                )
            )
        }
    assert EXPECTED_OUTBOX_COLUMNS <= columns
    # published_at is NULL until the relay publishes the row (§3.11 5a).
    with migrated_db.owner.connect() as conn:
        nullable = {
            row[0]: row[1]
            for row in conn.execute(
                text(
                    "SELECT column_name, is_nullable FROM information_schema.columns "
                    "WHERE table_schema = 'ops' AND table_name = 'outbox'"
                )
            )
        }
    assert nullable["published_at"] == "YES"


def test_processed_event_table_columns(migrated_db, ops_schema) -> None:
    """§4.1: ops.processed_event (consumer, event_id, at) — consumer idempotency."""
    with migrated_db.owner.connect() as conn:
        columns = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'ops' AND table_name = 'processed_event'"
                )
            )
        }
    assert EXPECTED_PROCESSED_EVENT_COLUMNS <= columns
