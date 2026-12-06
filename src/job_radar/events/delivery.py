"""Produce one Kafka message and wait for its delivery report."""

from __future__ import annotations

import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Final

from confluent_kafka import KafkaError, KafkaException, Producer

__all__ = ["epoch_ms", "produce_confirmed"]

# librdkafka reports every message within message.timeout.ms; this is only a safety margin.
REPORT_GRACE_SECONDS: Final = 5.0
POLL_SECONDS: Final = 0.05
EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)
ONE_MS: Final = timedelta(milliseconds=1)


def epoch_ms(moment: datetime) -> int:
    """Milliseconds since the epoch of a timezone-aware time (exact, no float rounding)."""
    return (moment - EPOCH) // ONE_MS


class _Delivery:
    """The delivery report of one message."""

    __slots__ = ("done", "error")

    def __init__(self) -> None:
        self.done = False
        self.error: KafkaError | None = None

    def __call__(self, err: KafkaError | None, _msg: object) -> None:
        self.done = True
        self.error = err


def produce_confirmed(
    producer: Producer,
    topic: str,
    *,
    key: bytes | None,
    value: bytes | None,
    headers: Sequence[tuple[str, bytes]],
    timestamp_ms: int,
    timeout_seconds: float,
) -> str | None:
    """Send one message; return None once the broker confirmed it, else the reason it failed.

    The delivery report is the only proof of delivery. ``timeout_seconds`` must match the
    producer's ``message.timeout.ms``.
    """
    delivery = _Delivery()
    try:
        producer.produce(
            topic,
            key=key,
            value=value,
            headers=list(headers),
            timestamp=timestamp_ms,
            on_delivery=delivery,
        )
    except (KafkaException, BufferError) as exc:
        return f"could not be queued: {exc}"
    deadline = time.monotonic() + timeout_seconds + REPORT_GRACE_SECONDS
    while not delivery.done and time.monotonic() < deadline:
        producer.poll(POLL_SECONDS)
    if not delivery.done:
        return "no delivery report"
    if delivery.error is not None:
        return str(delivery.error)
    return None
