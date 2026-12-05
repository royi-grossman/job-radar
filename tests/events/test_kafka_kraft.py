"""Kafka KRaft integration (real): produce→consume, consumer group, commit, reset.

Spec: docs/03-architecture.md §3.11 "Apache Kafka KRaft" (no ZooKeeper since
Kafka 4; `confluent-kafka`; official `apache/kafka` image); docs/adr/0003;
acceptance 5a-26/5a-27 + KRaft item. confluent-kafka `bootstrap.servers`;
single-node KRaft; no skipping. Consumer group; commit offset after processing;
reset offset earliest. Real testcontainer (see conftest); nothing is mocked.
"""

from __future__ import annotations

import time
import uuid

from confluent_kafka import KafkaException, TopicPartition

from tests.events.conftest import make_consumer, make_producer


def test_kafka_kraft_produce_consume_roundtrip(kafka_bootstrap_servers: str) -> None:
    topic = f"roundtrip-{uuid.uuid4().hex}"
    producer = make_producer(kafka_bootstrap_servers)
    producer.produce(topic, key=b"company:1", value=b'{"company_id": "company:1"}')
    undelivered = producer.flush(10.0)
    assert undelivered == 0  # flush returns undelivered count

    consumer = make_consumer(kafka_bootstrap_servers, group_id=f"roundtrip-{uuid.uuid4().hex}")
    consumer.subscribe([topic])
    try:
        message = None
        deadline = time.monotonic() + 20.0
        while message is None and time.monotonic() < deadline:
            candidate = consumer.poll(1.0)
            if candidate is None:
                continue
            error = candidate.error()
            if error is not None:
                raise KafkaException(error)
            message = candidate
        assert message is not None, "no message received"
        assert message.key() == b"company:1"
        assert message.value() == b'{"company_id": "company:1"}'
        assert message.topic() == topic
        assert message.partition() == 0
    finally:
        consumer.close()


def test_consumer_group_commit_offset_after_processing(kafka_bootstrap_servers: str) -> None:
    topic = f"commit-{uuid.uuid4().hex}"
    group = f"group-{uuid.uuid4().hex}"
    producer = make_producer(kafka_bootstrap_servers)
    for i in range(3):
        producer.produce(topic, key=f"k{i}".encode(), value=f"v{i}".encode())
    producer.flush(10.0)

    consumer = make_consumer(kafka_bootstrap_servers, group_id=group)
    consumer.subscribe([topic])
    processed: list[bytes] = []
    try:
        deadline = time.monotonic() + 20.0
        while len(processed) < 3 and time.monotonic() < deadline:
            message = consumer.poll(1.0)
            if message is None:
                continue
            error = message.error()
            if error is not None:
                raise KafkaException(error)
            value = message.value()
            assert value is not None
            processed.append(value)  # process...
        assert len(processed) == 3
        consumer.commit(asynchronous=False)  # ...then commit offset AFTER processing
        committed = {
            tp.partition: tp.offset
            for tp in consumer.committed([TopicPartition(topic, 0)], timeout=10.0)
        }
        assert committed[0] == 3
    finally:
        consumer.close()


def test_reset_consumer_group_offset_to_earliest(kafka_bootstrap_servers: str) -> None:
    topic = f"reset-{uuid.uuid4().hex}"
    group = f"classifier-reset-{uuid.uuid4().hex}"
    producer = make_producer(kafka_bootstrap_servers)
    for i in range(4):
        producer.produce(topic, key=f"k{i}".encode(), value=f"v{i}".encode())
    producer.flush(10.0)

    consumer = make_consumer(kafka_bootstrap_servers, group_id=group)
    consumer.subscribe([topic])
    try:
        import time

        seen = 0
        deadline = time.monotonic() + 20.0
        while seen < 4 and time.monotonic() < deadline:
            message = consumer.poll(1.0)
            if message is None:
                continue
            error = message.error()
            if error is not None:
                raise KafkaException(error)
            seen += 1
        assert seen == 4
        consumer.commit(asynchronous=False)
        # reset consumer-group offset to start (earliest)
        consumer.commit(offsets=[TopicPartition(topic, 0, 0)], asynchronous=False)
        committed = {
            tp.partition: tp.offset
            for tp in consumer.committed([TopicPartition(topic, 0)], timeout=10.0)
        }
        assert committed[0] == 0
        consumer.seek(TopicPartition(topic, 0, 0))
        # re-consume from beginning
        again = 0
        deadline = time.monotonic() + 20.0
        while again < 4 and time.monotonic() < deadline:
            message = consumer.poll(1.0)
            if message is None:
                continue
            error = message.error()
            if error is not None:
                raise KafkaException(error)
            again += 1
        assert again == 4
    finally:
        consumer.close()
