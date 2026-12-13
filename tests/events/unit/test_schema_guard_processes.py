"""The classifier and the relay stop at once on a schema that does not fit."""

import os
import subprocess
import sys

import pytest
from sqlalchemy import text

from job_radar.events.api import (
    EventSettings,
    Topic,
    ensure_topics,
    kafka_topic,
    make_producer,
)
from tests.conftest import ROOT, MigratedDb
from tests.events.unit.kafka_util import read_topic
from tests.events.unit.pipeline import publish

pytestmark = pytest.mark.integration


def _run(
    module: str, db: MigratedDb, settings: EventSettings
) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        [sys.executable, "-m", module],
        env={
            **os.environ,
            "RADAR_DB_CORE_URL": db.core.url.render_as_string(hide_password=False),
            "RADAR_KAFKA_BOOTSTRAP_SERVERS": settings.kafka_bootstrap_servers,
            "RADAR_TOPIC_PREFIX": settings.topic_prefix,
        },
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _make_stale(db: MigratedDb) -> None:
    with db.owner.begin() as conn:
        conn.execute(text("UPDATE public.alembic_version SET version_num = 'zz_other'"))


def _scalar(db: MigratedDb, statement: str) -> int:
    with db.owner.connect() as conn:
        return int(conn.execute(text(statement)).scalar_one())


def _assert_one_error(done: "subprocess.CompletedProcess[str]") -> None:
    output = done.stdout + done.stderr
    assert done.returncode == 1, output
    assert output.count("make migrate") == 1, output
    assert "Traceback" not in output


def test_classifier_exits_with_1_having_read_no_event(
    migrated_db: MigratedDb, event_settings: EventSettings
) -> None:
    ensure_topics(event_settings)
    producer = make_producer(event_settings)
    publish(migrated_db, event_settings, producer, Topic.POSTING_DISCOVERED, ["x"])
    _make_stale(migrated_db)

    done = _run("job_radar.classify.consumer", migrated_db, event_settings)

    _assert_one_error(done)
    assert _scalar(migrated_db, "SELECT count(*) FROM ops.processed_event") == 0
    assert _scalar(migrated_db, "SELECT count(*) FROM core.posting_facts") == 0


def test_relay_exits_with_1_having_sent_no_event(
    migrated_db: MigratedDb, event_settings: EventSettings
) -> None:
    ensure_topics(event_settings)
    with migrated_db.owner.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ops.outbox (topic, key, payload) "
                "VALUES ('posting.classified', '1', CAST(:p AS jsonb))"
            ),
            {"p": '{"v": 1, "replay": false, "posting_id": 1}'},
        )
    _make_stale(migrated_db)

    done = _run("job_radar.events.relay", migrated_db, event_settings)

    _assert_one_error(done)
    published = "SELECT count(*) FROM ops.outbox WHERE published_at IS NOT NULL"
    assert _scalar(migrated_db, published) == 0
    assert read_topic(event_settings, kafka_topic(Topic.POSTING_CLASSIFIED, event_settings)) == []
