"""Reuses the Kafka broker and per-test event environment of the events tests."""

from tests.events.acceptance.conftest import ev, kafka_broker

__all__ = ["ev", "kafka_broker"]
