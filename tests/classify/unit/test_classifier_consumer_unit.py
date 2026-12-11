"""The classifier consumer: handler behaviour and naming (needs Postgres)."""

import time
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.classify.api import RULES_VERSION, PostingForClassify, RulesStage, run_chain
from job_radar.classify.consumer import CONSUMER_NAME, RULES_CONSUMER, SPEC, handle
from job_radar.classify.store import load_facts
from job_radar.events.api import Event, Topic
from tests.classify.unit.test_facts_store_unit import _posting
from tests.conftest import MigratedDb


def _event(posting_id: int, *, replay: bool = False) -> Event:
    return Event(
        1, Topic.POSTING_DISCOVERED, str(posting_id), {"posting_id": posting_id}, 0, replay
    )


@pytest.mark.parametrize("replay", [False, True])
def test_the_classified_event_carries_the_replay_flag(
    migrated_db: MigratedDb, replay: bool
) -> None:
    posting_id = _posting(migrated_db, "Senior Backend Engineer")
    with Session(migrated_db.core) as session, session.begin():
        handle(session, _event(posting_id, replay=replay))
    (payload,) = _outbox(migrated_db)
    assert payload["replay"] is replay


def _outbox(db: MigratedDb) -> list[dict[str, Any]]:
    with db.owner.connect() as conn:
        rows = conn.execute(
            text("SELECT payload FROM ops.outbox WHERE topic = 'posting.classified' ORDER BY id")
        )
        return [row.payload for row in rows]


def test_consumer_name_follows_the_rules_version() -> None:
    assert RULES_CONSUMER[RULES_VERSION] == CONSUMER_NAME == SPEC.name
    assert SPEC.topics == (Topic.POSTING_DISCOVERED,)


def test_handle_stores_facts_and_announces_once(migrated_db: MigratedDb) -> None:
    posting_id = _posting(migrated_db, "Senior Backend Engineer")
    for _ in range(2):
        with Session(migrated_db.core) as session, session.begin():
            handle(session, _event(posting_id))
        time.sleep(0.01)
    with Session(migrated_db.core) as session:
        stored = load_facts(session, posting_id)
    assert stored == run_chain(
        PostingForClassify("Senior Backend Engineer", "body"), [RulesStage()]
    )
    payloads = _outbox(migrated_db)
    assert len(payloads) == 1
    with migrated_db.owner.connect() as conn:
        company_id = conn.execute(
            text("SELECT company_id FROM core.posting WHERE id = :p"), {"p": posting_id}
        ).scalar_one()
    assert {k: v for k, v in payloads[0].items() if k in {"posting_id", "company_id"}} == {
        "posting_id": posting_id,
        "company_id": company_id,
    }


def test_handle_ignores_a_missing_posting(migrated_db: MigratedDb) -> None:
    with Session(migrated_db.core) as session, session.begin():
        handle(session, _event(999))
    assert _outbox(migrated_db) == []
    with migrated_db.owner.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM core.posting_facts")).scalar_one() == 0
