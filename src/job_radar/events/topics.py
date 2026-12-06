"""Kafka topics: names and per-topic settings."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from job_radar.settings import EventSettings

__all__ = [
    "TOPIC_SPECS",
    "Topic",
    "TopicSpec",
    "dlq_topic",
    "kafka_topic",
    "retry_topic",
]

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
