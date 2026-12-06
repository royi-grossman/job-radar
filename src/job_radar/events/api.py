"""Public surface of the events module; other modules import only from here."""

from job_radar.events.outbox import ALLOWED_FIELDS, PAYLOAD_VERSION, enqueue
from job_radar.events.topics import (
    TOPIC_SPECS,
    Topic,
    TopicSpec,
    dlq_topic,
    kafka_topic,
    retry_topic,
)
from job_radar.settings import EventSettings

__all__ = [
    "ALLOWED_FIELDS",
    "PAYLOAD_VERSION",
    "TOPIC_SPECS",
    "EventSettings",
    "Topic",
    "TopicSpec",
    "dlq_topic",
    "enqueue",
    "kafka_topic",
    "retry_topic",
]
