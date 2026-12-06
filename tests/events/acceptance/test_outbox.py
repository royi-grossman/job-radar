"""Acceptance criteria 1-4: ``enqueue`` and the outbox row."""

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.events.api import Topic, enqueue
from tests.conftest import MigratedDb
from tests.events.acceptance.support import scalar

pytestmark = pytest.mark.integration

COUNT_ALL = "SELECT count(*) FROM ops.outbox"


def test_ac1_row_is_invisible_to_other_connections_before_commit(migrated_db: MigratedDb) -> None:
    with Session(migrated_db.core) as session:
        event_id = enqueue(session, Topic.POSTING_DISCOVERED, 1, {"posting_id": 1})
        assert isinstance(event_id, int)
        assert event_id > 0
        inside = session.execute(
            text("SELECT count(*) FROM ops.outbox WHERE id = :i"), {"i": event_id}
        ).scalar_one()
        assert inside == 1
        assert scalar(migrated_db.owner, COUNT_ALL) == 0
        session.commit()
    assert (
        scalar(migrated_db.owner, "SELECT count(*) FROM ops.outbox WHERE id = :i", i=event_id) == 1
    )


def test_ac1_rollback_leaves_no_row(migrated_db: MigratedDb) -> None:
    with Session(migrated_db.core) as session:
        enqueue(session, Topic.POSTING_DISCOVERED, 1, {"posting_id": 1})
        session.rollback()
    assert scalar(migrated_db.owner, COUNT_ALL) == 0


def test_ac1_ids_are_distinct_and_increasing(migrated_db: MigratedDb) -> None:
    with Session(migrated_db.core) as session:
        first = enqueue(session, Topic.POSTING_DISCOVERED, 1, {})
        second = enqueue(session, Topic.POSTING_DISCOVERED, 1, {})
        session.commit()
    assert second > first


@pytest.mark.parametrize("replay", [False, True])
def test_ac2_committed_row_has_topic_text_key_and_payload(
    migrated_db: MigratedDb, replay: bool
) -> None:
    fields: dict[str, int | str | None] = {
        "posting_id": 42,
        "source_key": "greenhouse",
        "lead_id": None,
    }
    with Session(migrated_db.core) as session:
        event_id = enqueue(session, Topic.POSTING_CLASSIFIED, 42, fields, replay=replay)
        session.commit()
    with migrated_db.owner.connect() as conn:
        row = conn.execute(
            text("SELECT topic, key, payload, published_at FROM ops.outbox WHERE id = :i"),
            {"i": event_id},
        ).one()
    assert row.topic == "posting.classified"
    assert row.key == "42"
    assert row.payload == {"v": 1, "replay": replay, **fields}
    assert row.published_at is None


@pytest.mark.parametrize(
    ("key", "stored"), [(0, "0"), ("abc-7", "abc-7"), (10**12, "1000000000000")]
)
def test_ac2_key_is_stored_as_text(migrated_db: MigratedDb, key: int | str, stored: str) -> None:
    with Session(migrated_db.core) as session:
        event_id = enqueue(session, Topic.COMPANY_CHANGED, key, {"company_id": 1})
        session.commit()
    assert (
        scalar(migrated_db.owner, "SELECT key FROM ops.outbox WHERE id = :i", i=event_id) == stored
    )


def test_ac2_value_of_exactly_64_characters_is_accepted(migrated_db: MigratedDb) -> None:
    hebrew = "ש" * 64
    with Session(migrated_db.core) as session:
        event_id = enqueue(session, Topic.POSTING_DISCOVERED, 1, {"source_key": hebrew})
        session.commit()
    payload = scalar(migrated_db.owner, "SELECT payload FROM ops.outbox WHERE id = :i", i=event_id)
    assert payload["source_key"] == hebrew


BAD_CALLS: list[Any] = [
    pytest.param("posting.discovered", "1", {}, TypeError, id="plain-string-topic"),
    pytest.param(Topic.POSTING_DISCOVERED, "", {}, ValueError, id="empty-key"),
    pytest.param(Topic.POSTING_DISCOVERED, "1", {"title": "x"}, ValueError, id="field-title"),
    pytest.param(Topic.POSTING_DISCOVERED, "1", {"body_text": "x"}, ValueError, id="field-body"),
    pytest.param(
        Topic.POSTING_DISCOVERED, "1", {"posting_id": 1, "title": "x"}, ValueError, id="mixed"
    ),
    pytest.param(
        Topic.POSTING_DISCOVERED, "1", {"posting_id": {"a": 1}}, ValueError, id="dict-value"
    ),
    pytest.param(Topic.POSTING_DISCOVERED, "1", {"posting_id": [1]}, ValueError, id="list-value"),
    pytest.param(Topic.POSTING_DISCOVERED, "1", {"posting_id": 1.5}, ValueError, id="float-value"),
    pytest.param(Topic.POSTING_DISCOVERED, "1", {"source_key": b"x"}, ValueError, id="bytes-value"),
    pytest.param(
        Topic.POSTING_DISCOVERED, "1", {"source_key": "x" * 5000}, ValueError, id="5000-chars"
    ),
    pytest.param(
        Topic.POSTING_DISCOVERED, "1", {"source_key": "x" * 65}, ValueError, id="65-chars"
    ),
    pytest.param(Topic.POSTING_DISCOVERED, "1", {"replay": True}, ValueError, id="field-replay"),
    pytest.param(Topic.POSTING_DISCOVERED, "1", {"v": 2}, ValueError, id="field-v"),
]


@pytest.mark.parametrize(("topic", "key", "fields", "error"), BAD_CALLS)
def test_ac3_invalid_input_raises_and_writes_no_row(
    migrated_db: MigratedDb, topic: Any, key: Any, fields: Any, error: type[Exception]
) -> None:
    with Session(migrated_db.core) as session:
        with pytest.raises(error):
            enqueue(session, topic, key, fields)
        session.commit()
    assert scalar(migrated_db.owner, COUNT_ALL) == 0


def test_ac4_core_row_and_event_are_atomic(migrated_db: MigratedDb) -> None:
    insert_company = text("INSERT INTO core.company (name) VALUES ('Acme')")
    with Session(migrated_db.core) as session:
        session.execute(insert_company)
        enqueue(session, Topic.COMPANY_CHANGED, 1, {"company_id": 1})
        session.rollback()
    assert scalar(migrated_db.owner, "SELECT count(*) FROM core.company") == 0
    assert scalar(migrated_db.owner, COUNT_ALL) == 0

    with Session(migrated_db.core) as session:
        session.execute(insert_company)
        enqueue(session, Topic.COMPANY_CHANGED, 1, {"company_id": 1})
        session.commit()
    assert scalar(migrated_db.owner, "SELECT count(*) FROM core.company") == 1
    assert scalar(migrated_db.owner, COUNT_ALL) == 1
