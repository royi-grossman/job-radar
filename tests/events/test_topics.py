"""Five topics, exactly; `<topic>.dlq` separate; consumer groups; keys; ordering.

Spec: docs/03-architecture.md §3.11 (topics/keys/consumers/duplicates/replay),
docs/adr/0003-kafka-outbox.md; acceptance docs/tests/events-outbox-acceptance.md
(5b-1..5b-10). Kafka KRaft + confluent-kafka; no skipping.
"""

from __future__ import annotations

import importlib
import time
import uuid
from collections.abc import Iterator

import pytest
from confluent_kafka import Consumer, KafkaException, Producer

from tests.events.conftest import (
    CONSUMER_GROUP_CLASSIFIER,
    CONSUMER_GROUP_EMBEDDER,
    CONSUMER_GROUP_SCORER,
    make_consumer,
    make_producer,
)

# Five topics, each carrying one kind of fact.
TOPIC_COMPANY_CHANGED = "company.changed"
TOPIC_POSTING_DISCOVERED = "posting.discovered"
TOPIC_POSTING_CLASSIFIED = "posting.classified"
TOPIC_LEAD_RANKED = "lead.ranked"
TOPIC_SOURCE_RUN = "source.run"

FIVE_TOPICS: frozenset[str] = frozenset(
    {
        TOPIC_COMPANY_CHANGED,
        TOPIC_POSTING_DISCOVERED,
        TOPIC_POSTING_CLASSIFIED,
        TOPIC_LEAD_RANKED,
        TOPIC_SOURCE_RUN,
    }
)


def dlq_topic(topic: str) -> str:
    """Dead-letter topic for ``topic``: ``<topic>.dlq``."""
    return f"{topic}.dlq"


def test_five_topics_exactly_and_dlq_separate() -> None:
    assert len(FIVE_TOPICS) == 5
    # DLQ topics are separate, named <topic>.dlq, and are not themselves facts.
    for topic in FIVE_TOPICS:
        assert dlq_topic(topic) not in FIVE_TOPICS
        assert dlq_topic(topic) == f"{topic}.dlq"
    assert FIVE_TOPICS.isdisjoint({dlq_topic(t) for t in FIVE_TOPICS})


def test_topics_module_exposes_the_five_topic_names() -> None:
    module = importlib.import_module("job_radar.events.topics")
    exported_strings: set[str] = {
        value
        for value in vars(module).values()
        if isinstance(value, str) and not value.startswith("__")
    }
    missing = FIVE_TOPICS - exported_strings
    assert not missing, f"job_radar.events.topics is missing topic names: {sorted(missing)}"


def _drain(
    consumer: Consumer, count: int, timeout_s: float = 15.0
) -> list[tuple[bytes, bytes, int]]:
    """Poll ``count`` messages; return (key, value, partition); raise on Kafka error."""
    received: list[tuple[bytes, bytes, int]] = []
    deadline = time.monotonic() + timeout_s
    while len(received) < count and time.monotonic() < deadline:
        message = consumer.poll(1.0)
        if message is None:
            continue
        error = message.error()
        if error is not None:
            raise KafkaException(error)
        key = message.key()
        value = message.value()
        partition = message.partition()
        assert key is not None
        assert value is not None
        assert partition is not None
        received.append((key, value, partition))
    assert len(received) == count, f"expected {count} messages, got {len(received)}"
    return received


@pytest.fixture
def producer(kafka_bootstrap_servers: str) -> Iterator[Producer]:
    prod = make_producer(kafka_bootstrap_servers)
    try:
        yield prod
    finally:
        prod.flush(10.0)


def test_messages_for_same_key_are_ordered(
    kafka_bootstrap_servers: str, producer: Producer
) -> None:
    topic = f"ordering-{uuid.uuid4().hex}"
    key = b"posting:123"
    producer.produce(topic, key=key, value=b"posting.discovered")
    producer.produce(topic, key=key, value=b"posting.classified")
    producer.flush(10.0)

    consumer = make_consumer(kafka_bootstrap_servers, group_id=f"ordering-{uuid.uuid4().hex}")
    consumer.subscribe([topic])
    try:
        received = _drain(consumer, count=2)
    finally:
        consumer.close()
    values = [value for _, value, _ in received]
    assert values == [b"posting.discovered", b"posting.classified"]


def test_same_key_lands_on_same_partition_per_entity_ordering(
    kafka_bootstrap_servers: str, producer: Producer
) -> None:
    topic = f"keys-{uuid.uuid4().hex}"
    # Two entities, interleaved; assert key->same partition + per-key order.
    events: list[tuple[bytes, bytes]] = [
        (b"posting:A", b"A1"),
        (b"posting:B", b"B1"),
        (b"posting:A", b"A2"),
        (b"posting:B", b"B2"),
    ]
    for key, value in events:
        producer.produce(topic, key=key, value=value)
    producer.flush(10.0)

    consumer = make_consumer(kafka_bootstrap_servers, group_id=f"keys-{uuid.uuid4().hex}")
    consumer.subscribe([topic])
    try:
        received = _drain(consumer, count=len(events))
    finally:
        consumer.close()

    partitions_by_key: dict[bytes, set[int]] = {}
    order_by_key: dict[bytes, list[bytes]] = {}
    for key, value, partition in received:
        partitions_by_key.setdefault(key, set()).add(partition)
        order_by_key.setdefault(key, []).append(value)

    for key in (b"posting:A", b"posting:B"):
        assert len(partitions_by_key[key]) == 1, "same key must land on the same partition"
    assert order_by_key[b"posting:A"] == [b"A1", b"A2"]
    assert order_by_key[b"posting:B"] == [b"B1", b"B2"]


def test_classifier_and_embedder_read_posting_discovered_independently(
    kafka_bootstrap_servers: str, producer: Producer
) -> None:
    topic = TOPIC_POSTING_DISCOVERED
    value = b'{"posting_id": "posting:1"}'
    producer.produce(topic, key=b"posting:1", value=value)
    producer.flush(10.0)

    classifier = make_consumer(kafka_bootstrap_servers, group_id=CONSUMER_GROUP_CLASSIFIER)
    embedder = make_consumer(kafka_bootstrap_servers, group_id=CONSUMER_GROUP_EMBEDDER)
    classifier.subscribe([topic])
    embedder.subscribe([topic])
    try:
        classifier_msgs = _drain(classifier, count=1)
        embedder_msgs = _drain(embedder, count=1)
    finally:
        classifier.close()
        embedder.close()
    # Both independent stages receive the same event; neither affects the other.
    assert classifier_msgs[0][1] == value
    assert embedder_msgs[0][1] == value
    assert CONSUMER_GROUP_CLASSIFIER != CONSUMER_GROUP_EMBEDDER


def test_scorer_reads_posting_classified_and_company_changed(
    kafka_bootstrap_servers: str, producer: Producer
) -> None:
    # Spec mapping (§3.11): scorer reads posting.classified + company.changed, group "scorer".
    assert CONSUMER_GROUP_SCORER == "scorer"
    producer.produce(
        TOPIC_POSTING_CLASSIFIED, key=b"posting:1", value=b'{"posting_id": "posting:1"}'
    )
    producer.produce(TOPIC_COMPANY_CHANGED, key=b"company:1", value=b'{"company_id": "company:1"}')
    producer.flush(10.0)
    scorer = make_consumer(kafka_bootstrap_servers, group_id=CONSUMER_GROUP_SCORER)
    scorer.subscribe([TOPIC_POSTING_CLASSIFIED, TOPIC_COMPANY_CHANGED])
    received_topics: set[str] = set()
    try:
        deadline = time.monotonic() + 20.0
        while len(received_topics) < 2 and time.monotonic() < deadline:
            message = scorer.poll(1.0)
            if message is None:
                continue
            error = message.error()
            if error is not None:
                raise KafkaException(error)
            topic_name = message.topic()
            if topic_name is not None:
                received_topics.add(topic_name)
    finally:
        scorer.close()
    assert received_topics == {TOPIC_POSTING_CLASSIFIED, TOPIC_COMPANY_CHANGED}
