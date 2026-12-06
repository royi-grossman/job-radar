"""Acceptance criterion 17: explicit topic creation."""

import pytest

from job_radar.events.api import Topic, ensure_topics
from tests.events.acceptance.support import (
    EventsEnv,
    create_topic_directly,
    partition_count,
    topic_config,
    topic_names,
    try_produce,
)

pytestmark = pytest.mark.integration

THIRTY_DAYS_MS = "2592000000"

# (logical topic name, partitions, retention.ms), literal from the spec table.
MAIN_TOPICS = [
    ("posting.discovered", 3, "-1"),
    ("posting.classified", 3, "-1"),
    ("company.changed", 1, "-1"),
    ("lead.ranked", 1, "-1"),
    ("source.run", 1, THIRTY_DAYS_MS),
]


def _logical(names: set[str] | tuple[str, ...], prefix: str) -> set[str]:
    """Names without the prefix (the spec does not say if returned names carry it)."""
    return {name.removeprefix(prefix) for name in names}


def test_ac17_creates_all_topics_with_partitions_retention_dlq_and_one_retry(
    ev: EventsEnv,
) -> None:
    created = ev.ensure(*Topic)

    expected = {name for name, _, _ in MAIN_TOPICS}
    expected |= {f"{name}.dlq" for name in expected}
    expected.add("posting.discovered.retry")
    assert len(created) == len(set(created)) == 11
    assert _logical(created, ev.prefix) == expected
    existing = topic_names(ev.bootstrap, ev.prefix)
    assert existing == {f"{ev.prefix}{name}" for name in expected}
    for name, partitions, retention in MAIN_TOPICS:
        children = [name, f"{name}.dlq"]
        if name == "posting.discovered":
            children.append(f"{name}.retry")
        for child in children:
            full = f"{ev.prefix}{child}"
            assert partition_count(ev.bootstrap, full) == partitions, child
            assert topic_config(ev.bootstrap, full)["retention.ms"] == retention, child


def test_ac17_second_call_creates_nothing_and_raises_nothing(ev: EventsEnv) -> None:
    ev.ensure(*Topic)
    before = topic_names(ev.bootstrap, ev.prefix)

    again = ev.ensure(*Topic)

    assert again == ()
    assert topic_names(ev.bootstrap, ev.prefix) == before


def test_ac17_default_is_every_topic(ev: EventsEnv) -> None:
    created = ensure_topics(ev.settings)

    assert len(created) == 11
    assert len(topic_names(ev.bootstrap, ev.prefix)) == 11


def test_ac17_requested_subset_creates_only_its_topics(ev: EventsEnv) -> None:
    created = ev.ensure(Topic.SOURCE_RUN)

    assert _logical(created, ev.prefix) == {"source.run", "source.run.dlq"}
    assert topic_names(ev.bootstrap, ev.prefix) == {
        f"{ev.prefix}source.run",
        f"{ev.prefix}source.run.dlq",
    }
    assert (
        topic_config(ev.bootstrap, f"{ev.prefix}source.run.dlq")["retention.ms"] == THIRTY_DAYS_MS
    )


def test_ac17_existing_topic_is_left_unchanged(ev: EventsEnv) -> None:
    create_topic_directly(ev.bootstrap, f"{ev.prefix}posting.discovered", partitions=1)

    created = ev.ensure(Topic.POSTING_DISCOVERED)

    assert _logical(created, ev.prefix) == {"posting.discovered.dlq", "posting.discovered.retry"}
    assert partition_count(ev.bootstrap, f"{ev.prefix}posting.discovered") == 1


def test_ac17_producing_to_an_uncreated_topic_fails(ev: EventsEnv) -> None:
    topic = f"{ev.prefix}posting.discovered"

    error = try_produce(ev.bootstrap, topic)

    assert error is not None
    assert topic not in topic_names(ev.bootstrap, ev.prefix)
