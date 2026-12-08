"""enqueue: payload shape, validation and transaction behaviour (real Postgres)."""

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.events.api import Topic, enqueue, enqueue_many
from tests.conftest import MigratedDb


def _outbox_rows(db: MigratedDb) -> list[Any]:
    with db.owner.connect() as conn:
        return list(
            conn.execute(text("SELECT id, topic, key, payload FROM ops.outbox ORDER BY id")).all()
        )


def test_row_is_invisible_before_commit_and_absent_after_rollback(migrated_db: MigratedDb) -> None:
    with Session(migrated_db.core) as session:
        event_id = enqueue(session, Topic.POSTING_DISCOVERED, 7, {"posting_id": 7})
        assert event_id > 0
        assert _outbox_rows(migrated_db) == []
        session.rollback()
    assert _outbox_rows(migrated_db) == []


def test_committed_row_has_topic_text_key_and_payload(migrated_db: MigratedDb) -> None:
    with Session(migrated_db.core) as session:
        event_id = enqueue(
            session, Topic.POSTING_DISCOVERED, 7, {"posting_id": 7, "source_key": "greenhouse"}
        )
        replayed = enqueue(session, Topic.LEAD_RANKED, "abc", {"lead_id": None}, replay=True)
        session.commit()
    first, second = _outbox_rows(migrated_db)
    assert (first.id, first.topic, first.key) == (event_id, "posting.discovered", "7")
    assert first.payload == {"v": 1, "replay": False, "posting_id": 7, "source_key": "greenhouse"}
    assert (second.id, second.topic, second.key) == (replayed, "lead.ranked", "abc")
    assert second.payload == {"v": 1, "replay": True, "lead_id": None}


@pytest.mark.parametrize(
    ("topic", "key", "fields", "error"),
    [
        ("posting.discovered", 1, {}, TypeError),
        (Topic.POSTING_DISCOVERED, "", {}, ValueError),
        (Topic.POSTING_DISCOVERED, 1, {"title": "x"}, ValueError),
        (Topic.POSTING_DISCOVERED, 1, {"body_text": "x"}, ValueError),
        (Topic.POSTING_DISCOVERED, 1, {"posting_id": {"a": 1}}, ValueError),
        (Topic.POSTING_DISCOVERED, 1, {"posting_id": 1.5}, ValueError),
        (Topic.POSTING_DISCOVERED, 1, {"posting_id": True}, ValueError),
        (Topic.POSTING_DISCOVERED, 1, {"source_key": "x" * 5000}, ValueError),
        (Topic.POSTING_DISCOVERED, 1, {"replay": True}, ValueError),
        (Topic.POSTING_DISCOVERED, 1, {"v": 2}, ValueError),
        (Topic.POSTING_DISCOVERED, None, {}, ValueError),
    ],
)
def test_invalid_input_raises_and_writes_no_row(
    migrated_db: MigratedDb, topic: Any, key: Any, fields: Any, error: type[Exception]
) -> None:
    with Session(migrated_db.core) as session:
        with pytest.raises(error):
            enqueue(session, topic, key, fields)
        session.commit()
    assert _outbox_rows(migrated_db) == []


def test_string_of_64_characters_is_accepted(migrated_db: MigratedDb) -> None:
    with Session(migrated_db.core) as session:
        enqueue(session, Topic.POSTING_DISCOVERED, 1, {"source_key": "x" * 64})
        session.commit()
    assert len(_outbox_rows(migrated_db)) == 1


def test_business_row_and_event_commit_or_roll_back_together(migrated_db: MigratedDb) -> None:
    insert = text("INSERT INTO core.company (name) VALUES ('acme')")
    with Session(migrated_db.core) as session:
        session.execute(insert)
        enqueue(session, Topic.COMPANY_CHANGED, 1, {"company_id": 1})
        session.rollback()
    with Session(migrated_db.core) as session:
        session.execute(insert)
        enqueue(session, Topic.COMPANY_CHANGED, 1, {"company_id": 1})
        session.commit()
    with migrated_db.owner.connect() as conn:
        companies = conn.execute(text("SELECT count(*) FROM core.company")).scalar_one()
    assert companies == 1
    assert len(_outbox_rows(migrated_db)) == 1


def test_enqueue_many_writes_the_same_rows_as_enqueue(migrated_db: MigratedDb) -> None:
    events: list[Any] = [
        (1, {"posting_id": 1, "source_key": "greenhouse"}),
        ("b", {"posting_id": 2}),
    ]
    with Session(migrated_db.core) as session:
        single = [enqueue(session, Topic.POSTING_DISCOVERED, key, f) for key, f in events]
        many = enqueue_many(session, Topic.POSTING_DISCOVERED, events)
        session.commit()
    rows = _outbox_rows(migrated_db)
    assert many == [row.id for row in rows[2:]]
    assert single == [row.id for row in rows[:2]]
    assert [(r.topic, r.key, r.payload) for r in rows[:2]] == [
        (r.topic, r.key, r.payload) for r in rows[2:]
    ]


def test_enqueue_many_with_replay_and_no_events(migrated_db: MigratedDb) -> None:
    with Session(migrated_db.core) as session:
        assert enqueue_many(session, Topic.LEAD_RANKED, []) == []
        ids = enqueue_many(session, Topic.LEAD_RANKED, [("a", {"lead_id": 1})], replay=True)
        session.commit()
    (row,) = _outbox_rows(migrated_db)
    assert ([row.id], row.payload) == (ids, {"v": 1, "replay": True, "lead_id": 1})


@pytest.mark.parametrize(
    "bad",
    [
        (2, {"title": "x"}),
        ("", {"posting_id": 1}),
        (2, {"posting_id": {"a": 1}}),
        (2, {"source_key": "x" * 5000}),
    ],
)
def test_enqueue_many_with_one_invalid_event_writes_nothing(
    migrated_db: MigratedDb, bad: Any
) -> None:
    with Session(migrated_db.core) as session:
        with pytest.raises(ValueError, match=r"key|field"):
            enqueue_many(session, Topic.POSTING_DISCOVERED, [(1, {"posting_id": 1}), bad])
        session.commit()
    assert _outbox_rows(migrated_db) == []
