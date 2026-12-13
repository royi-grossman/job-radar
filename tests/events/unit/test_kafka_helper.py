"""The topic reader waits, for a limited time, while a partition has no leader yet."""

import itertools
import time
from types import SimpleNamespace
from typing import Any

import pytest
from confluent_kafka import KafkaError, KafkaException

from job_radar.events.api import EventSettings
from tests.events.unit import kafka_util

SETTINGS = EventSettings(kafka_bootstrap_servers="127.0.0.1:1")


class _FakeClock:
    """Time that only moves when it is looked at or slept through."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        self.now += 0.05
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _fake_consumer(monkeypatch: pytest.MonkeyPatch, failures: float) -> list[int]:
    """Replace the consumer: the first ``failures`` watermark reads find no leader."""
    calls: list[int] = []
    counter = itertools.count(1)

    class FakeConsumer:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def list_topics(self, topic: str, **_kwargs: Any) -> SimpleNamespace:
            partition = SimpleNamespace(leader=1, error=None)
            found = SimpleNamespace(partitions={0: partition}, error=None)
            return SimpleNamespace(topics={topic: found})

        def get_watermark_offsets(self, *_args: Any, **_kwargs: Any) -> tuple[int, int]:
            number = next(counter)
            calls.append(number)
            if number > 100_000:
                raise AssertionError("the reader never gave up")
            if number <= failures:
                raise KafkaException(KafkaError(KafkaError.NOT_LEADER_FOR_PARTITION))
            return (0, 0)

        def assign(self, *_args: Any) -> None:
            pass

        def unassign(self) -> None:
            pass

        def close(self) -> None:
            pass

    clock = _FakeClock()
    monkeypatch.setattr(kafka_util, "Consumer", FakeConsumer)
    monkeypatch.setattr(time, "monotonic", clock.monotonic)
    monkeypatch.setattr(time, "sleep", clock.sleep)
    return calls


def test_reading_survives_a_pending_leader(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_consumer(monkeypatch, failures=3)

    assert kafka_util.read_topic(SETTINGS, "topic") == []

    assert len(calls) == 4


def test_reading_gives_up_when_the_leader_never_comes(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_consumer(monkeypatch, failures=float("inf"))

    with pytest.raises(Exception) as caught:
        kafka_util.read_topic(SETTINGS, "topic")

    assert not isinstance(caught.value, AssertionError)
    assert len(calls) > 1
