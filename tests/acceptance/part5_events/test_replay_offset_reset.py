"""Replay: resetting a consumer group offset re-classifies history.

Spec requirements:
* §3.11 5b: "A Makefile target resets the classifier consumer group offset to
  the start of posting.discovered. Every posting is classified again with the
  new rules or prompt version." (Q8.)
* §5.7: "Every posting is classified again with the new rules or prompt
  version, and old verdicts are kept as history."
* ADR 0003 (Why): "Replay: resetting a consumer group offset re-classifies or
  re-scores history after a rule or prompt change. A plain queue cannot do
  this without a custom script." (Q3.)

These tests exercise the Kafka consumer-group offset reset (the replay
trigger) against a real broker, plus the spec-declared Postgres behaviour
where the implementation exists.

Assumptions (spec is silent):
* Replay clears or bypasses ops.processed_event for the replaying consumer,
  otherwise idempotency marks would block re-classification — see the open
  question in the issues list. This file marks that interaction as an open
  spec question rather than asserting an un-specified behaviour.
"""

from __future__ import annotations

from sqlalchemy import text

import pytest

try:
    from job_radar.events import consumer as events_consumer
except ImportError:  # part 5 not implemented yet
    events_consumer = None

from .conftest import (
    consume_records,
    produce_records,
    reset_group_to_beginning,
)  # noqa: PLC0415

requires_consumer = pytest.mark.skipif(
    events_consumer is None,
    reason="job_radar.events.consumer not implemented yet (part 5)",
)


def test_reset_group_offset_to_start_redelivers_history(
    kafka_bootstrap, kafka_topic
) -> None:
    """Q3/Q8: moving a group's offset back to the start re-delivers past events.

    This is what makes replay possible without a one-off script: the broker
    keeps each event after it is read (§3.11 5a).
    """
    import uuid

    group = f"replay-test-{uuid.uuid4().hex[:8]}"
    events = [(f"posting-{i}", f'{{"posting_id": "posting-{i}"}}') for i in range(5)]
    produce_records(kafka_bootstrap, kafka_topic, events)

    # Consume once to the end and commit.
    first = consume_records(
        kafka_bootstrap, kafka_topic, group, expected=5, from_beginning=True
    )
    assert [m.key().decode() for m in first] == [f"posting-{i}" for i in range(5)]

    # Replay: reset the group to the start of the topic.
    reset_group_to_beginning(kafka_bootstrap, kafka_topic, group)

    # The same events are delivered again, in order.
    second = consume_records(
        kafka_bootstrap, kafka_topic, group, expected=5, from_beginning=False
    )
    assert [m.key().decode() for m in second] == [f"posting-{i}" for i in range(5)]


@requires_consumer
def test_replay_re_classifies_every_posting(migrated_db, kafka_bootstrap, kafka_topic) -> None:
    """Q8: after the offset reset, every posting is classified again.

    The implementation must process the re-delivered posting.discovered events
    and write fresh classification rows (one row per stage that ran).
    """
    pytest.skip(
        "Open spec question: replay resets the Kafka offset, but "
        "ops.processed_event already contains the event ids under §3.11 5b's "
        "plain idempotency rule ('if the event id is already present, the "
        "consumer skips the work'), so replay would do nothing — "
        "contradicting §5.7 ('Every posting is classified again'). The "
        "replay × processed_event interaction must be decided before this "
        "test can assert behaviour; see "
        "test_replay_must_deal_with_processed_event_marks."
    )


@requires_consumer
def test_replay_keeps_old_verdicts_as_history(migrated_db) -> None:
    """§5.7: old verdicts are kept as history in the classification table.

    Replay inserts new classification rows; it never deletes or overwrites
    earlier ones.
    """
    pytest.skip(
        "Open spec question: replay resets the Kafka offset, but "
        "ops.processed_event already contains the event ids under §3.11 5b's "
        "plain idempotency rule ('if the event id is already present, the "
        "consumer skips the work'), so replay would do nothing — "
        "contradicting §5.7 ('Every posting is classified again'). The "
        "replay × processed_event interaction must be decided before this "
        "test can assert behaviour; see "
        "test_replay_must_deal_with_processed_event_marks."
    )


@requires_consumer
def test_replay_must_deal_with_processed_event_marks(migrated_db) -> None:
    """OPEN SPEC QUESTION (not asserted).

    Replay resets the Kafka offset, but ops.processed_event still contains the
    event ids of the original run. Under the plain idempotency rule
    ("if the event id is already present, the consumer skips the work"),
    replay would do nothing. The spec says "Every posting is classified
    again" (§5.7), so either replay clears processed_event for the replaying
    consumer, or consumers re-process regardless of the mark during replay.
    This must be decided before the consumer is implemented; see the issues
    list.
    """
    pytest.skip(
        "Open spec question: replay resets the Kafka offset to re-deliver "
        "events, but ops.processed_event already contains those event ids "
        "under §3.11 5b's plain idempotency rule ('if the event id is "
        "already present, the consumer skips the work'), so replay would do "
        "nothing — contradicting §5.7 ('Every posting is classified again'). "
        "The replay × processed_event interaction is undecided; see the "
        "issues list."
    )
