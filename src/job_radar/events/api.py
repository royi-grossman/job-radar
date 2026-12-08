"""Public surface of the events module; other modules import only from here."""

from job_radar.events.cleanup import delete_processed_events, delete_published_outbox
from job_radar.events.consumer import (
    ConsumerRunner,
    ConsumerSpec,
    Event,
    Handler,
    Outcome,
    TemporaryError,
    TemporaryKind,
)
from job_radar.events.delivery import make_producer
from job_radar.events.outbox import ALLOWED_FIELDS, PAYLOAD_VERSION, enqueue, enqueue_many
from job_radar.events.redrive import redrive
from job_radar.events.relay import RELAY_LOCK_ID, RelayResult, relay_once, run_relay
from job_radar.events.topics import (
    TOPIC_SPECS,
    Topic,
    TopicSpec,
    dlq_topic,
    ensure_topics,
    kafka_topic,
    retry_topic,
)
from job_radar.settings import EventSettings

__all__ = [
    "ALLOWED_FIELDS",
    "PAYLOAD_VERSION",
    "RELAY_LOCK_ID",
    "TOPIC_SPECS",
    "ConsumerRunner",
    "ConsumerSpec",
    "Event",
    "EventSettings",
    "Handler",
    "Outcome",
    "RelayResult",
    "TemporaryError",
    "TemporaryKind",
    "Topic",
    "TopicSpec",
    "delete_processed_events",
    "delete_published_outbox",
    "dlq_topic",
    "enqueue",
    "enqueue_many",
    "ensure_topics",
    "kafka_topic",
    "make_producer",
    "redrive",
    "relay_once",
    "retry_topic",
    "run_relay",
]
