"""Topic name helpers: prefix, retry and dead-letter names."""

import pytest

from job_radar.events.api import (
    TOPIC_SPECS,
    EventSettings,
    Topic,
    dlq_topic,
    kafka_topic,
    retry_topic,
)


def test_names_are_built_from_the_prefix_and_the_topic_value() -> None:
    settings = EventSettings(topic_prefix="t1.")
    assert kafka_topic(Topic.POSTING_DISCOVERED, settings) == "t1.posting.discovered"
    assert dlq_topic(Topic.POSTING_DISCOVERED, settings) == "t1.posting.discovered.dlq"
    assert retry_topic(Topic.POSTING_DISCOVERED, settings) == "t1.posting.discovered.retry"


def test_default_prefix_is_empty() -> None:
    assert kafka_topic(Topic.SOURCE_RUN, EventSettings()) == "source.run"


@pytest.mark.parametrize("topic", [t for t in Topic if not TOPIC_SPECS[t].one_event_per_key])
def test_retry_topic_is_refused_unless_one_event_per_key(topic: Topic) -> None:
    with pytest.raises(ValueError, match=topic.value):
        retry_topic(topic, EventSettings())


def test_every_topic_has_a_spec_and_a_dead_letter_name() -> None:
    settings = EventSettings(topic_prefix="p.")
    for topic in Topic:
        assert topic in TOPIC_SPECS
        assert dlq_topic(topic, settings) == f"p.{topic.value}.dlq"
