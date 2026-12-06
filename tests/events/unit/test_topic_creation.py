"""ensure_topics against a real broker with topic auto-creation off."""

import os
import subprocess
import sys
import time

from confluent_kafka import Producer
from confluent_kafka.admin import AdminClient
from confluent_kafka.admin._config import ConfigResource

from job_radar.events.api import (
    TOPIC_SPECS,
    EventSettings,
    Topic,
    dlq_topic,
    ensure_topics,
    kafka_topic,
    retry_topic,
)


def _partitions(settings: EventSettings, name: str) -> int:
    admin = AdminClient({"bootstrap.servers": settings.kafka_bootstrap_servers})
    deadline = time.monotonic() + 15
    while True:
        count = len(admin.list_topics(name, timeout=10).topics[name].partitions)
        if count or time.monotonic() > deadline:
            return count
        time.sleep(0.2)


def _retention(settings: EventSettings, name: str) -> str:
    admin = AdminClient({"bootstrap.servers": settings.kafka_bootstrap_servers})
    resource = ConfigResource(ConfigResource.Type.TOPIC, name)
    (future,) = admin.describe_configs([resource]).values()
    return str(future.result(10)["retention.ms"].value)


def test_creates_main_dlq_and_retry_topics_with_the_specified_shape(
    event_settings: EventSettings,
) -> None:
    created = ensure_topics(event_settings)

    expected = set()
    for topic in Topic:
        expected |= {kafka_topic(topic, event_settings), dlq_topic(topic, event_settings)}
        if TOPIC_SPECS[topic].one_event_per_key:
            expected.add(retry_topic(topic, event_settings))
    assert set(created) == expected
    assert len(expected) == 11
    for topic in Topic:
        spec = TOPIC_SPECS[topic]
        names = [kafka_topic(topic, event_settings), dlq_topic(topic, event_settings)]
        if spec.one_event_per_key:
            names.append(retry_topic(topic, event_settings))
        for name in names:
            assert _partitions(event_settings, name) == spec.partitions
            assert _retention(event_settings, name) == str(spec.retention_ms)
    assert _partitions(event_settings, kafka_topic(Topic.POSTING_DISCOVERED, event_settings)) == 3
    assert _retention(event_settings, dlq_topic(Topic.SOURCE_RUN, event_settings)) == "2592000000"


def test_second_call_creates_nothing_and_changes_nothing(event_settings: EventSettings) -> None:
    ensure_topics(event_settings, [Topic.SOURCE_RUN])
    assert ensure_topics(event_settings, [Topic.SOURCE_RUN]) == ()
    name = kafka_topic(Topic.SOURCE_RUN, event_settings)
    assert _partitions(event_settings, name) == 1


def test_only_the_requested_topics_are_created(event_settings: EventSettings) -> None:
    created = ensure_topics(event_settings, [Topic.LEAD_RANKED])
    assert set(created) == {
        kafka_topic(Topic.LEAD_RANKED, event_settings),
        dlq_topic(Topic.LEAD_RANKED, event_settings),
    }


def test_a_missing_topic_is_not_created_by_producing_to_it(event_settings: EventSettings) -> None:
    settings = event_settings
    errors: list[object] = []
    producer = Producer(
        {
            "bootstrap.servers": settings.kafka_bootstrap_servers,
            "message.timeout.ms": 3000,
        }
    )
    producer.produce(
        kafka_topic(Topic.LEAD_RANKED, settings),
        value=b"x",
        on_delivery=lambda err, _msg: errors.append(err),
    )
    producer.flush(15)
    assert len(errors) == 1
    assert errors[0] is not None


def test_command_line_prints_the_created_names(event_settings: EventSettings) -> None:
    env = {
        **os.environ,
        "RADAR_KAFKA_BOOTSTRAP_SERVERS": event_settings.kafka_bootstrap_servers,
        "RADAR_TOPIC_PREFIX": event_settings.topic_prefix,
    }
    done = subprocess.run(
        [sys.executable, "-m", "job_radar.events.topics"],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert kafka_topic(Topic.POSTING_DISCOVERED, event_settings) in done.stdout.split()
    assert retry_topic(Topic.POSTING_DISCOVERED, event_settings) in done.stdout.split()
