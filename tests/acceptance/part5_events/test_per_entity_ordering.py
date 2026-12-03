"""Per-entity ordering: the same key always lands on the same partition.

Spec requirements:
* §3.11 5b: "Each event carries a key: the company id or the posting id.
  Events for one entity stay in order because they land on the same
  partition."
* Q9: "Why does each event carry a key, and what breaks if two events for the
  same posting land on different partitions?" — without the key, per-posting
  order is lost (e.g. a "classified" event could be consumed before the
  "discovered" event it builds on).

All tests below run against a real Kafka broker; they do not depend on the
not-yet-written job_radar.events implementation.
"""

from __future__ import annotations

from collections import defaultdict

import pytest

try:
    from confluent_kafka import NewTopic
except ImportError:  # confluent-kafka not installed
    NewTopic = None

requires_kafka = pytest.mark.skipif(
    NewTopic is None,
    reason="confluent-kafka not installed",
)

from .conftest import consume_records, produce_records  # noqa: PLC0415


@requires_kafka
def test_same_key_always_lands_on_the_same_partition(
    kafka_bootstrap, kafka_admin
) -> None:
    """Q9: key-based partitioning keeps one entity's events in order."""
    topic = "test-order-multi-partition"
    futures = kafka_admin.create_topics(
        [NewTopic(topic, num_partitions=3, replication_factor=1)]
    )
    for _, future in futures.items():
        future.result()

    key = "posting-42"
    records = [(key, f'{{"seq": {i}}}') for i in range(20)]
    produce_records(kafka_bootstrap, topic, records)

    messages = consume_records(
        kafka_bootstrap, topic, "test-order-group", expected=20
    )
    partitions = {m.partition() for m in messages}
    assert len(partitions) == 1, f"same key landed on {partitions}"

    # Production order is preserved within that partition.
    seqs = [int(m.value().decode().split('"seq": ')[1].rstrip("}")) for m in messages]
    assert seqs == list(range(20))


@requires_kafka
def test_different_keys_can_use_different_partitions(kafka_bootstrap, kafka_admin) -> None:
    """Keys are the partitioning unit; different keys may go to different partitions."""
    topic = "test-order-spread"
    futures = kafka_admin.create_topics(
        [NewTopic(topic, num_partitions=3, replication_factor=1)]
    )
    for _, future in futures.items():
        future.result()

    records = [(f"key-{i}", f'{{"i": {i}}}') for i in range(60)]
    produce_records(kafka_bootstrap, topic, records)

    messages = consume_records(
        kafka_bootstrap, topic, "test-order-spread-group", expected=60
    )
    per_key: dict[str, set[int]] = defaultdict(set)
    for m in messages:
        per_key[m.key().decode()].add(m.partition())
    # Every key is confined to exactly one partition.
    assert all(len(partitions) == 1 for partitions in per_key.values())


@requires_kafka
def test_events_for_one_entity_stay_in_order_across_stages(
    kafka_bootstrap, kafka_admin
) -> None:
    """§3.11 5b: discovered → classified → ranked for one posting stay ordered.

    All three events carry the posting id as key, so a single consumer group
    reading one partition observes them in production order.
    """
    topic = "posting.discovered"
    futures = kafka_admin.create_topics(
        [NewTopic(topic, num_partitions=1, replication_factor=1)]
    )
    for _, future in futures.items():
        future.result()

    posting = "posting-7"
    events = [
        (posting, '{"event": "discovered", "posting_id": "posting-7"}'),
        (posting, '{"event": "classified", "posting_id": "posting-7", "verdict": "fit"}'),
        (posting, '{"event": "ranked", "posting_id": "posting-7", "score": 82}'),
    ]
    produce_records(kafka_bootstrap, topic, events)

    messages = consume_records(
        kafka_bootstrap, topic, "test-order-stage-group", expected=3
    )
    payloads = [m.value().decode() for m in messages]
    assert '"event": "discovered"' in payloads[0]
    assert '"event": "classified"' in payloads[1]
    assert '"event": "ranked"' in payloads[2]
