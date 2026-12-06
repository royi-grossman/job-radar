"""Events: transactional outbox, Kafka and idempotent consumers."""

from __future__ import annotations

from job_radar.db.models import Outbox, ProcessedEvent
from job_radar.events.consumer import Callback, bypass_idempotency, handle_event, work
from job_radar.events.outbox import enqueue, read_unpublished
from job_radar.events.relay import (
    make_consumer,
    make_producer,
    relay_once,
    shared_producer,
)
from job_radar.events.topics import (
    COMPANY_CHANGED,
    DLQ_SUFFIX,
    LEAD_RANKED,
    POSTING_CLASSIFIED,
    POSTING_DISCOVERED,
    SOURCE_RUN,
    TOPICS,
    Consumer,
    Topic,
    consumers,
    dlq_topic,
)

__all__ = [
    "COMPANY_CHANGED",
    "DLQ_SUFFIX",
    "LEAD_RANKED",
    "POSTING_CLASSIFIED",
    "POSTING_DISCOVERED",
    "SOURCE_RUN",
    "TOPICS",
    "Callback",
    "Consumer",
    "Outbox",
    "ProcessedEvent",
    "Topic",
    "bypass_idempotency",
    "consumers",
    "dlq_topic",
    "enqueue",
    "handle_event",
    "make_consumer",
    "make_producer",
    "read_unpublished",
    "relay_once",
    "shared_producer",
    "work",
]
