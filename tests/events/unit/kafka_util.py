"""Small Kafka helpers for the events unit tests."""

import time
from dataclasses import dataclass

from confluent_kafka import (
    Consumer,
    ConsumerGroupTopicPartitions,
    KafkaError,
    KafkaException,
    TopicPartition,
)
from confluent_kafka.admin import AdminClient
from confluent_kafka.cimpl import NewTopic

from job_radar.events.api import EventSettings
from job_radar.events.redrive import LEADER_PENDING

LEADER_WAIT_SECONDS = 10.0
RETRY_SECONDS = 0.2


@dataclass(slots=True, frozen=True)
class Msg:
    """A message read back from a topic."""

    partition: int
    offset: int
    key: str
    value: bytes
    headers: dict[str, bytes]
    timestamp_ms: int


def create_topics(settings: EventSettings, names: dict[str, int]) -> None:
    """Create topics (name -> partitions) and wait until they exist."""
    admin = AdminClient({"bootstrap.servers": settings.kafka_bootstrap_servers})
    futures = admin.create_topics([NewTopic(n, p, 1) for n, p in names.items()])
    for future in futures.values():
        future.result(30)


def _watermarks(consumer: Consumer, tp: TopicPartition) -> tuple[int, int]:
    """Low and high offsets; retries while a new topic's partition has no leader yet."""
    deadline = time.monotonic() + LEADER_WAIT_SECONDS
    while True:
        try:
            return consumer.get_watermark_offsets(tp, timeout=10)
        except KafkaException as exc:
            error: KafkaError = exc.args[0]
            if error.code() not in LEADER_PENDING or time.monotonic() >= deadline:
                raise
            time.sleep(RETRY_SECONDS)


def read_topic(settings: EventSettings, topic: str) -> list[Msg]:
    """Every message currently in the topic, partition by partition."""
    consumer = Consumer(
        {
            "bootstrap.servers": settings.kafka_bootstrap_servers,
            "group.id": f"reader-{time.monotonic_ns()}",
            "enable.auto.commit": False,
        }
    )
    try:
        meta = consumer.list_topics(topic, timeout=10).topics[topic]
        messages: list[Msg] = []
        for partition in sorted(meta.partitions):
            low, high = _watermarks(consumer, TopicPartition(topic, partition))
            if high <= low:
                continue
            consumer.assign([TopicPartition(topic, partition, low)])
            seen = 0
            deadline = time.monotonic() + 20
            while seen < high - low and time.monotonic() < deadline:
                m = consumer.poll(1.0)
                if m is None or m.error() is not None:
                    continue
                seen += 1
                key = m.key()
                raw = m.headers() or []
                items = raw.items() if isinstance(raw, dict) else raw
                messages.append(
                    Msg(
                        partition=partition,
                        offset=m.offset() or 0,
                        key=key.decode() if key else "",
                        value=m.value() or b"",
                        headers={
                            k: v.encode() if isinstance(v, str) else (v or b"") for k, v in items
                        },
                        timestamp_ms=m.timestamp()[1],
                    )
                )
            consumer.unassign()
        return messages
    finally:
        consumer.close()


def committed_offset(settings: EventSettings, group: str, topic: str, partition: int) -> int:
    """The offset the group has committed for one partition (-1001 when none)."""
    consumer = Consumer(
        {
            "bootstrap.servers": settings.kafka_bootstrap_servers,
            "group.id": group,
            "enable.auto.commit": False,
        }
    )
    try:
        (tp,) = consumer.committed([TopicPartition(topic, partition)], timeout=10)
        return tp.offset
    finally:
        consumer.close()


def move_committed_offset(
    settings: EventSettings, group: str, topic: str, partition: int, offset: int
) -> None:
    """Set the group's committed offset (the group must have no active members)."""
    admin = AdminClient({"bootstrap.servers": settings.kafka_bootstrap_servers})
    request = ConsumerGroupTopicPartitions(group, [TopicPartition(topic, partition, offset)])
    for future in admin.alter_consumer_group_offsets([request]).values():
        future.result(30)
