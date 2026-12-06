"""Kafka topics: names, per-topic settings and explicit creation."""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from confluent_kafka import KafkaError, KafkaException
from confluent_kafka.admin import AdminClient
from confluent_kafka.cimpl import NewTopic

from job_radar.settings import EventSettings

__all__ = [
    "TOPIC_SPECS",
    "Topic",
    "TopicSpec",
    "dlq_topic",
    "ensure_topics",
    "kafka_topic",
    "retry_topic",
]

ADMIN_TIMEOUT_SECONDS = 30.0
LEADER_POLL_SECONDS = 0.1
THIRTY_DAYS_MS = 30 * 24 * 60 * 60 * 1000


class Topic(StrEnum):
    """The five fact topics (each carries one kind of fact)."""

    POSTING_DISCOVERED = "posting.discovered"
    POSTING_CLASSIFIED = "posting.classified"
    COMPANY_CHANGED = "company.changed"
    LEAD_RANKED = "lead.ranked"
    SOURCE_RUN = "source.run"


@dataclass(slots=True, frozen=True)
class TopicSpec:
    """How a topic is created. ``retention_ms`` of -1 keeps messages forever."""

    partitions: int
    retention_ms: int
    one_event_per_key: bool


TOPIC_SPECS: Mapping[Topic, TopicSpec] = MappingProxyType(
    {
        Topic.POSTING_DISCOVERED: TopicSpec(3, -1, one_event_per_key=True),
        Topic.POSTING_CLASSIFIED: TopicSpec(3, -1, one_event_per_key=False),
        Topic.COMPANY_CHANGED: TopicSpec(1, -1, one_event_per_key=False),
        Topic.LEAD_RANKED: TopicSpec(1, -1, one_event_per_key=False),
        Topic.SOURCE_RUN: TopicSpec(1, THIRTY_DAYS_MS, one_event_per_key=False),
    }
)


def kafka_topic(topic: Topic, settings: EventSettings) -> str:
    """The Kafka topic name: the prefix plus the topic value."""
    return settings.topic_prefix + topic.value


def retry_topic(topic: Topic, settings: EventSettings) -> str:
    """The retry topic; only topics with ``one_event_per_key`` have one."""
    if not TOPIC_SPECS[topic].one_event_per_key:
        raise ValueError(f"{topic.value} has no retry topic")
    return kafka_topic(topic, settings) + ".retry"


def dlq_topic(topic: Topic, settings: EventSettings) -> str:
    """The dead-letter topic."""
    return kafka_topic(topic, settings) + ".dlq"


def _wanted(topic: Topic, settings: EventSettings) -> Iterable[str]:
    yield kafka_topic(topic, settings)
    yield dlq_topic(topic, settings)
    if TOPIC_SPECS[topic].one_event_per_key:
        yield retry_topic(topic, settings)


def ensure_topics(
    settings: EventSettings, topics: Iterable[Topic] | None = None
) -> tuple[str, ...]:
    """Create the main, ``.dlq`` and (when needed) ``.retry`` topics; return the new names.

    Topics that already exist are left as they are.
    """
    admin = AdminClient({"bootstrap.servers": settings.kafka_bootstrap_servers})
    new_topics: list[NewTopic] = []
    for topic in Topic if topics is None else topics:
        spec = TOPIC_SPECS[topic]
        new_topics.extend(
            NewTopic(
                name,
                num_partitions=spec.partitions,
                replication_factor=1,
                config={"retention.ms": str(spec.retention_ms)},
            )
            for name in _wanted(topic, settings)
        )
    created: list[str] = []
    futures = admin.create_topics(
        new_topics, operation_timeout=ADMIN_TIMEOUT_SECONDS, request_timeout=ADMIN_TIMEOUT_SECONDS
    )
    for name, future in futures.items():
        try:
            future.result()
        except KafkaException as exc:
            if exc.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
                raise
        else:
            created.append(name)
    _wait_for_leaders(admin, created)
    return tuple(created)


def _wait_for_leaders(admin: AdminClient, names: list[str]) -> None:
    """Wait until every new topic has a leader for each partition, so it can be used at once."""
    deadline = time.monotonic() + ADMIN_TIMEOUT_SECONDS
    while names and time.monotonic() < deadline:
        known = admin.list_topics(timeout=ADMIN_TIMEOUT_SECONDS).topics
        if all(
            name in known
            and known[name].error is None
            and known[name].partitions
            and all(p.leader >= 0 and p.error is None for p in known[name].partitions.values())
            for name in names
        ):
            return
        time.sleep(LEADER_POLL_SECONDS)


def main() -> None:
    created = ensure_topics(EventSettings.from_env())
    print("\n".join(created) if created else "no new topics")


if __name__ == "__main__":
    main()
