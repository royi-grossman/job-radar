"""Kafka topic names."""

from __future__ import annotations

from enum import StrEnum

# Suffix appended to a topic name for its dead-letter topic: ``<topic>.dlq``.
DLQ_SUFFIX = ".dlq"


class Topic(StrEnum):
    """The five fact topics (each carries one kind of fact)."""

    COMPANY_CHANGED = "company.changed"
    POSTING_DISCOVERED = "posting.discovered"
    POSTING_CLASSIFIED = "posting.classified"
    LEAD_RANKED = "lead.ranked"
    SOURCE_RUN = "source.run"


TOPICS: tuple[Topic, ...] = (
    Topic.COMPANY_CHANGED,
    Topic.POSTING_DISCOVERED,
    Topic.POSTING_CLASSIFIED,
    Topic.LEAD_RANKED,
    Topic.SOURCE_RUN,
)

COMPANY_CHANGED = Topic.COMPANY_CHANGED
POSTING_DISCOVERED = Topic.POSTING_DISCOVERED
POSTING_CLASSIFIED = Topic.POSTING_CLASSIFIED
LEAD_RANKED = Topic.LEAD_RANKED
SOURCE_RUN = Topic.SOURCE_RUN


def dlq_topic(topic: Topic | str) -> str:
    """Dead-letter topic for ``topic``: ``<topic>.dlq``."""
    return f"{topic}{DLQ_SUFFIX}"


class Consumer(StrEnum):
    """Consumer group names (independent readers of the same events)."""

    CLASSIFIER = "classifier"
    EMBEDDER = "embedder"
    SCORER = "scorer"
    API_SSE = "api_sse"


# Consumer registry: every known consumer group.
consumers: frozenset[Consumer] = frozenset(Consumer)
