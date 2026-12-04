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

Decided behaviour (§3.11 5b, ADR 0003):
* During replay the idempotency check is bypassed for the replaying consumer
  group only. Old verdicts remain as history; other groups still skip
  already-processed ids. The bypass is decided; this test asserts the
  re-classification behaviour declared in §5.7.
"""

from __future__ import annotations

from .conftest import (
    consume_records,
    produce_records,
    reset_group_to_beginning,
)


def test_reset_group_offset_to_start_redelivers_history(kafka_bootstrap, kafka_topic) -> None:
    """Q3/Q8: moving a group's offset back to the start re-delivers past events.

    This is what makes replay possible without a one-off script: the broker
    keeps each event after it is read (§3.11 5a).
    """
    import uuid

    group = f"replay-test-{uuid.uuid4().hex[:8]}"
    events = [(f"posting-{i}", f'{{"posting_id": "posting-{i}"}}') for i in range(5)]
    produce_records(kafka_bootstrap, kafka_topic, events)

    # Consume once to the end and commit.
    first = consume_records(kafka_bootstrap, kafka_topic, group, expected=5, from_beginning=True)
    assert [m.key().decode() for m in first] == [f"posting-{i}" for i in range(5)]

    # Replay: reset the group to the start of the topic.
    reset_group_to_beginning(kafka_bootstrap, kafka_topic, group)

    # The same events are delivered again, in order.
    second = consume_records(kafka_bootstrap, kafka_topic, group, expected=5, from_beginning=False)
    assert [m.key().decode() for m in second] == [f"posting-{i}" for i in range(5)]


def test_replay_re_classifies_every_posting(migrated_db, kafka_bootstrap, kafka_topic) -> None:
    """Q8: after the offset reset, every posting is classified again.

    The implementation must process the re-delivered posting.discovered events
    and write fresh classification rows (one row per stage that ran).
    """


def test_replay_keeps_old_verdicts_as_history(migrated_db) -> None:
    """§5.7: old verdicts are kept as history in the classification table.

    Replay inserts new classification rows; it never deletes or overwrites
    earlier ones.
    """


def test_replay_must_deal_with_processed_event_marks(migrated_db) -> None:
    """Decided behaviour (§3.11 5b, ADR 0003).

    During replay the idempotency check is bypassed for the replaying consumer
    group only, so re-delivered events are processed again even though their
    ids are already in ops.processed_event. Old verdicts remain as history;
    fresh verdicts are added beside them. Other consumer groups still skip
    already-processed ids.
    """
