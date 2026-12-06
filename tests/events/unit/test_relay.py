"""relay_once against real Postgres (as radar_core) and a real Kafka."""

import json
import logging
from dataclasses import replace
from typing import Any

import pytest
from confluent_kafka import Producer
from sqlalchemy import text
from sqlalchemy.engine import Engine

from job_radar.events.api import EventSettings, Topic, kafka_topic
from job_radar.events.relay import make_producer, relay_once
from tests.conftest import MigratedDb
from tests.events.unit.kafka_util import create_topics, read_topic


def _insert(engine: Engine, topic: str, key: str, n: int = 1, **fields: Any) -> list[int]:
    ids: list[int] = []
    with engine.begin() as conn:
        for i in range(n):
            payload = json.dumps({"v": 1, "replay": False, "posting_id": i, **fields})
            ids.append(
                conn.execute(
                    text(
                        "INSERT INTO ops.outbox (topic, key, payload) "
                        "VALUES (:t, :k, CAST(:p AS jsonb)) RETURNING id"
                    ),
                    {"t": topic, "k": key, "p": payload},
                ).scalar_one()
            )
    return ids


def _unsent(engine: Engine) -> list[int]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id FROM ops.outbox WHERE published_at IS NULL ORDER BY id")
        )
        return [r[0] for r in rows]


@pytest.fixture
def producer(event_settings: EventSettings) -> Producer:
    return make_producer(event_settings)


def test_publishes_in_order_with_header_key_value_and_timestamp(
    migrated_db: MigratedDb, event_settings: EventSettings, producer: Producer
) -> None:
    name = kafka_topic(Topic.POSTING_CLASSIFIED, event_settings)
    create_topics(event_settings, {name: 1})
    ids = _insert(migrated_db.core, "posting.classified", "42", 3)

    result = relay_once(migrated_db.core, producer, event_settings)

    assert (result.published, result.locked_out, result.failed_id) == (3, False, None)
    assert _unsent(migrated_db.core) == []
    messages = read_topic(event_settings, name)
    assert [m.headers["event_id"] for m in messages] == [str(i).encode() for i in ids]
    assert {m.key for m in messages} == {"42"}
    assert [json.loads(m.value)["posting_id"] for m in messages] == [0, 1, 2]
    assert json.loads(messages[0].value)["v"] == 1
    assert b" " not in messages[0].value
    with migrated_db.owner.connect() as conn:
        created = conn.execute(
            text(
                "SELECT (extract(epoch FROM created_at) * 1000)::bigint FROM ops.outbox "
                "ORDER BY id LIMIT 1"
            )
        ).scalar_one()
    assert abs(messages[0].timestamp_ms - created) <= 1
    again = relay_once(migrated_db.core, producer, event_settings)
    assert (again.published, again.locked_out, again.failed_id) == (0, False, None)


def test_batch_size_limits_a_pass(
    migrated_db: MigratedDb, event_settings: EventSettings, producer: Producer
) -> None:
    create_topics(event_settings, {kafka_topic(Topic.LEAD_RANKED, event_settings): 1})
    _insert(migrated_db.core, "lead.ranked", "1", 25)
    settings = (
        EventSettings(**{**event_settings.__dict__, "relay_batch_size": 10})
        if False
        else event_settings
    )
    settings = replace(event_settings, relay_batch_size=10)
    counts = [relay_once(migrated_db.core, producer, settings).published for _ in range(3)]
    assert counts == [10, 10, 5]


def test_stops_at_the_first_failed_row_and_resumes_there(
    migrated_db: MigratedDb, event_settings: EventSettings, producer: Producer
) -> None:
    settings = replace(event_settings, delivery_timeout_seconds=3.0)
    producer = make_producer(settings)
    good = kafka_topic(Topic.POSTING_CLASSIFIED, settings)
    missing = kafka_topic(Topic.LEAD_RANKED, settings)
    create_topics(settings, {good: 1})
    first = _insert(migrated_db.core, "posting.classified", "7", 2)
    bad = _insert(migrated_db.core, "lead.ranked", "7")
    after = _insert(migrated_db.core, "posting.classified", "7", 2)

    result = relay_once(migrated_db.core, producer, settings)

    assert result.published == 2
    assert result.failed_id == bad[0]
    assert _unsent(migrated_db.core) == bad + after
    assert len(read_topic(settings, good)) == 2

    create_topics(settings, {missing: 1})
    result = relay_once(migrated_db.core, producer, settings)
    assert (result.published, result.failed_id) == (3, None)
    ids = [int(m.headers["event_id"]) for m in read_topic(settings, good)]
    assert ids == first + after
    assert [int(m.headers["event_id"]) for m in read_topic(settings, missing)] == bad


def test_unknown_topic_name_stops_the_pass_and_is_logged(
    migrated_db: MigratedDb,
    event_settings: EventSettings,
    producer: Producer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    create_topics(event_settings, {kafka_topic(Topic.POSTING_CLASSIFIED, event_settings): 1})
    _insert(migrated_db.core, "posting.classified", "1")
    bad = _insert(migrated_db.core, "posting discovered", "1")
    later = _insert(migrated_db.core, "posting.classified", "1")
    with caplog.at_level(logging.ERROR, logger="job_radar.events"):
        result = relay_once(migrated_db.core, producer, event_settings)
    assert (result.published, result.failed_id) == (1, bad[0])
    assert _unsent(migrated_db.core) == bad + later
    assert str(bad[0]) in caplog.text


def test_unreachable_broker_marks_nothing_and_rows_are_published_later(
    migrated_db: MigratedDb, event_settings: EventSettings
) -> None:
    name = kafka_topic(Topic.POSTING_CLASSIFIED, event_settings)
    create_topics(event_settings, {name: 1})
    ids = _insert(migrated_db.core, "posting.classified", "1", 2)
    dead = replace(
        event_settings, kafka_bootstrap_servers="127.0.0.1:1", delivery_timeout_seconds=2.0
    )
    result = relay_once(migrated_db.core, make_producer(dead), dead)
    assert (result.published, result.failed_id) == (0, ids[0])
    assert _unsent(migrated_db.core) == ids
    result = relay_once(migrated_db.core, make_producer(event_settings), event_settings)
    assert result.published == 2


def test_rows_marked_unsent_after_a_crash_are_published_again_with_the_same_event_id(
    migrated_db: MigratedDb, event_settings: EventSettings, producer: Producer
) -> None:
    name = kafka_topic(Topic.POSTING_CLASSIFIED, event_settings)
    create_topics(event_settings, {name: 1})
    ids = _insert(migrated_db.core, "posting.classified", "9", 2)
    relay_once(migrated_db.core, producer, event_settings)
    with migrated_db.core.begin() as conn:
        conn.execute(text("UPDATE ops.outbox SET published_at = NULL"))

    result = relay_once(migrated_db.core, producer, event_settings)

    assert result.published == 2
    sent = [int(m.headers["event_id"]) for m in read_topic(event_settings, name)]
    assert sent == ids + ids


def test_producer_is_idempotent_and_waits_for_all_replicas(
    monkeypatch: pytest.MonkeyPatch, event_settings: EventSettings
) -> None:
    captured: dict[str, Any] = {}

    def fake_producer(config: dict[str, Any]) -> None:
        captured.update(config)

    monkeypatch.setattr("job_radar.events.relay.Producer", fake_producer)
    make_producer(replace(event_settings, delivery_timeout_seconds=7.5))
    assert captured["enable.idempotence"] in (True, "true")
    assert captured["acks"] == "all"
    assert captured["message.timeout.ms"] == 7500
    assert captured["bootstrap.servers"] == event_settings.kafka_bootstrap_servers
