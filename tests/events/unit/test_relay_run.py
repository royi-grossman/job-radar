"""run_relay and the relay command line (real Postgres and Kafka)."""

import json
import os
import subprocess
import sys
import threading
import time
from typing import Any, cast

from confluent_kafka import KafkaError, KafkaException, Producer
from sqlalchemy import text
from sqlalchemy.engine import Engine

from job_radar.events.api import EventSettings, Topic, kafka_topic, make_producer, run_relay
from tests.conftest import MigratedDb
from tests.events.unit.kafka_util import create_topics, read_topic


def _insert(engine: Engine, n: int) -> list[int]:
    with engine.begin() as conn:
        return [
            conn.execute(
                text(
                    "INSERT INTO ops.outbox (topic, key, payload) "
                    "VALUES ('posting.classified', '1', CAST(:p AS jsonb)) RETURNING id"
                ),
                {"p": json.dumps({"v": 1, "replay": False, "posting_id": i})},
            ).scalar_one()
            for i in range(n)
        ]


def _wait_published(engine: Engine, count: int, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with engine.connect() as conn:
            done = conn.execute(
                text("SELECT count(*) FROM ops.outbox WHERE published_at IS NOT NULL")
            ).scalar_one()
        if done >= count:
            return
        time.sleep(0.1)
    raise AssertionError(f"{count} rows were not published in {timeout} s")


def test_loop_publishes_a_row_inserted_while_running_and_stops_on_request(
    migrated_db: MigratedDb, event_settings: EventSettings
) -> None:
    name = kafka_topic(Topic.POSTING_CLASSIFIED, event_settings)
    create_topics(event_settings, {name: 1})
    stop = threading.Event()
    thread = threading.Thread(
        target=run_relay,
        args=(migrated_db.core, make_producer(event_settings), event_settings, stop),
    )
    thread.start()
    try:
        time.sleep(0.3)  # let the loop do a few empty passes first
        ids = _insert(migrated_db.core, 1)
        _wait_published(migrated_db.core, 1)
    finally:
        stop.set()
        thread.join(timeout=10)
    assert not thread.is_alive()
    assert [int(m.headers["event_id"]) for m in read_topic(event_settings, name)] == ids


def test_loop_survives_a_database_error(
    migrated_db: MigratedDb, event_settings: EventSettings
) -> None:
    name = kafka_topic(Topic.POSTING_CLASSIFIED, event_settings)
    create_topics(event_settings, {name: 1})
    with migrated_db.owner.begin() as conn:
        conn.execute(text("ALTER TABLE ops.outbox RENAME TO outbox_away"))
    stop = threading.Event()
    thread = threading.Thread(
        target=run_relay,
        args=(migrated_db.core, make_producer(event_settings), event_settings, stop),
    )
    thread.start()
    try:
        time.sleep(0.5)
        assert thread.is_alive()
        with migrated_db.owner.begin() as conn:
            conn.execute(text("ALTER TABLE ops.outbox_away RENAME TO outbox"))
        _insert(migrated_db.core, 1)
        _wait_published(migrated_db.core, 1)
    finally:
        stop.set()
        thread.join(timeout=10)
    assert not thread.is_alive()


class _FatalProducer:
    """A producer whose every send fails with a fatal error."""

    def __init__(self) -> None:
        self.sends = 0

    def produce(self, *_args: Any, **_kwargs: Any) -> None:
        self.sends += 1
        raise KafkaException(KafkaError(KafkaError._FATAL, "producer was fenced", fatal=True))

    def poll(self, _timeout: float) -> int:
        return 0


def test_loop_replaces_a_producer_that_failed_for_good(
    migrated_db: MigratedDb, event_settings: EventSettings
) -> None:
    name = kafka_topic(Topic.POSTING_CLASSIFIED, event_settings)
    create_topics(event_settings, {name: 1})
    ids = _insert(migrated_db.core, 2)
    broken = _FatalProducer()
    stop = threading.Event()
    thread = threading.Thread(
        target=run_relay,
        args=(migrated_db.core, cast(Producer, broken), event_settings, stop),
    )
    thread.start()
    try:
        _wait_published(migrated_db.core, 2)
    finally:
        stop.set()
        thread.join(timeout=10)
    assert not thread.is_alive()
    assert broken.sends >= 1
    assert [int(m.headers["event_id"]) for m in read_topic(event_settings, name)] == ids


def _relay_env(db: MigratedDb, settings: EventSettings) -> dict[str, str]:
    return {
        **os.environ,
        "RADAR_DB_CORE_URL": db.core.url.render_as_string(hide_password=False),
        "RADAR_KAFKA_BOOTSTRAP_SERVERS": settings.kafka_bootstrap_servers,
        "RADAR_TOPIC_PREFIX": settings.topic_prefix,
    }


def test_command_line_once_publishes_pending_rows_and_exits_zero(
    migrated_db: MigratedDb, event_settings: EventSettings
) -> None:
    name = kafka_topic(Topic.POSTING_CLASSIFIED, event_settings)
    create_topics(event_settings, {name: 1})
    ids = _insert(migrated_db.core, 3)
    done = subprocess.run(
        [sys.executable, "-m", "job_radar.events.relay", "--once"],
        env=_relay_env(migrated_db, event_settings),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert [int(m.headers["event_id"]) for m in read_topic(event_settings, name)] == ids


def test_command_line_without_a_database_url_fails(
    migrated_db: MigratedDb, event_settings: EventSettings
) -> None:
    env = _relay_env(migrated_db, event_settings)
    del env["RADAR_DB_CORE_URL"]
    done = subprocess.run(
        [sys.executable, "-m", "job_radar.events.relay", "--once"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode != 0
    assert "RADAR_DB_CORE_URL" in done.stderr


def test_command_line_rejects_unknown_flags() -> None:
    done = subprocess.run(
        [sys.executable, "-m", "job_radar.events.relay", "--bogus"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 2
