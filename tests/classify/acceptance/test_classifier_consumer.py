"""The classifier consumer: facts and the follow-up event, replays, misses and failures."""

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.classify import consumer
from job_radar.classify.api import Method
from job_radar.events.api import ConsumerSpec, Outcome, Topic
from tests.classify.acceptance.consumer_support import (
    ENVELOPE_KEYS,
    add_company,
    add_posting,
    assert_row_equals,
    classified_keys,
    classified_payloads,
    discovered,
    expected_facts,
    facts_row,
    facts_rows,
    run_handler,
    set_body,
)
from tests.conftest import MigratedDb
from tests.events.acceptance.support import (
    EventsEnv,
    drain,
    enqueue_commit,
    processed_ids,
    read_topic,
    scalar,
    send_event,
    step_until,
)

pytestmark = pytest.mark.integration

DISCOVERED = Topic.POSTING_DISCOVERED
SENIOR_BODY = "You will mentor juniors.\n5+ years of experience in Python."


def _posting(db: MigratedDb, title: str, body: str = "") -> tuple[int, int]:
    company = add_company(db.owner)
    return add_posting(db.owner, title, body, company), company


def test_consumer_identity_and_wiring() -> None:
    assert consumer.CONSUMER_NAME == "classifier-v1"
    assert isinstance(consumer.SPEC, ConsumerSpec)
    assert consumer.SPEC.name == consumer.CONSUMER_NAME
    assert consumer.SPEC.topics == (Topic.POSTING_DISCOVERED,)
    assert consumer.SPEC.handler is consumer.handle


def test_a_discovered_posting_gets_one_facts_row_equal_to_the_rules_chain(
    migrated_db: MigratedDb,
) -> None:
    posting_id, company = _posting(migrated_db, "Senior Backend Engineer", SENIOR_BODY)
    run_handler(migrated_db.core, consumer.handle, discovered(posting_id, company))
    (row,) = facts_rows(migrated_db.core)
    assert row["posting_id"] == posting_id
    assert_row_equals(row, expected_facts("Senior Backend Engineer", SENIOR_BODY))
    assert row["method"] == Method.RULES.value


def test_the_classified_event_has_exactly_the_posting_and_company_ids(
    migrated_db: MigratedDb,
) -> None:
    posting_id, company = _posting(migrated_db, "Senior Backend Engineer", SENIOR_BODY)
    run_handler(migrated_db.core, consumer.handle, discovered(posting_id, company))
    (payload,) = classified_payloads(migrated_db.core)
    assert {k: v for k, v in payload.items() if k not in ENVELOPE_KEYS} == {
        "posting_id": posting_id,
        "company_id": company,
    }
    assert classified_keys(migrated_db.core) == [str(posting_id)]


def test_the_facts_row_and_the_event_commit_together(migrated_db: MigratedDb) -> None:
    posting_id, company = _posting(migrated_db, "Senior Backend Engineer", SENIOR_BODY)
    with Session(migrated_db.core) as session:
        consumer.handle(session, discovered(posting_id, company))
        session.rollback()
    assert facts_rows(migrated_db.core) == []
    assert classified_payloads(migrated_db.core) == []


def test_reprocessing_unchanged_facts_sends_nothing_and_keeps_the_timestamp(
    migrated_db: MigratedDb,
) -> None:
    posting_id, company = _posting(migrated_db, "Senior Backend Engineer", SENIOR_BODY)
    run_handler(migrated_db.core, consumer.handle, discovered(posting_id, company, event_id=1))
    stamp = facts_row(migrated_db.core, posting_id)["classified_at"]
    run_handler(migrated_db.core, consumer.handle, discovered(posting_id, company, event_id=2))
    assert len(classified_payloads(migrated_db.core)) == 1
    assert len(facts_rows(migrated_db.core)) == 1
    assert facts_row(migrated_db.core, posting_id)["classified_at"] == stamp


def test_a_body_change_that_changes_a_fact_updates_the_row_and_sends_one_more_event(
    migrated_db: MigratedDb,
) -> None:
    posting_id, company = _posting(migrated_db, "Backend Developer", "We build services.")
    run_handler(migrated_db.core, consumer.handle, discovered(posting_id, company, event_id=1))
    before = facts_row(migrated_db.core, posting_id)
    assert before["min_years"] is None
    set_body(migrated_db.owner, posting_id, "5+ years of experience in Go.")
    run_handler(migrated_db.core, consumer.handle, discovered(posting_id, company, event_id=2))
    after = facts_row(migrated_db.core, posting_id)
    assert after["min_years"] == 5
    assert_row_equals(after, expected_facts("Backend Developer", "5+ years of experience in Go."))
    assert after["classified_at"] > before["classified_at"]
    assert len(facts_rows(migrated_db.core)) == 1
    assert len(classified_payloads(migrated_db.core)) == 2


def test_a_posting_the_rules_cannot_decide_is_stored_as_needs_a_look_with_its_evidence(
    migrated_db: MigratedDb,
) -> None:
    posting_id, company = _posting(migrated_db, "Backend Developer", "We build services.")
    run_handler(migrated_db.core, consumer.handle, discovered(posting_id, company))
    expected = expected_facts("Backend Developer", "We build services.")
    assert expected.method is Method.NONE
    assert expected.evidence
    row = facts_row(migrated_db.core, posting_id)
    assert row["method"] == "none"
    assert_row_equals(row, expected)
    assert len(classified_payloads(migrated_db.core)) == 1


@pytest.mark.parametrize(
    ("title", "body"),
    [
        ("מפתח/ת Full Stack", "עד שנתיים ניסיון"),
        ("מנהל/ת מכירות", ""),
        ("Software Engineer", ""),
    ],
)
def test_hebrew_and_empty_bodies_are_classified_without_error(
    migrated_db: MigratedDb, title: str, body: str
) -> None:
    posting_id, company = _posting(migrated_db, title, body)
    run_handler(migrated_db.core, consumer.handle, discovered(posting_id, company))
    assert_row_equals(facts_row(migrated_db.core, posting_id), expected_facts(title, body))


def test_an_event_for_a_missing_posting_writes_nothing(migrated_db: MigratedDb) -> None:
    run_handler(migrated_db.core, consumer.handle, discovered(777777, 1))
    assert facts_rows(migrated_db.core) == []
    assert classified_payloads(migrated_db.core) == []


def test_a_failing_facts_insert_leaves_no_facts_and_no_event(migrated_db: MigratedDb) -> None:
    posting_id, company = _posting(migrated_db, "Senior Backend Engineer", SENIOR_BODY)
    _break_inserts(migrated_db)
    with Session(migrated_db.core) as session:
        with pytest.raises(Exception, match="facts insert refused"):
            consumer.handle(session, discovered(posting_id, company))
        session.rollback()
    assert facts_rows(migrated_db.core) == []
    assert classified_payloads(migrated_db.core) == []


def test_a_failing_event_insert_leaves_no_facts(migrated_db: MigratedDb) -> None:
    posting_id, company = _posting(migrated_db, "Senior Backend Engineer", SENIOR_BODY)
    with migrated_db.owner.begin() as conn:
        conn.execute(
            text(
                "CREATE FUNCTION ops.refuse_outbox() RETURNS trigger LANGUAGE plpgsql AS "
                "$$ BEGIN RAISE EXCEPTION 'outbox insert refused'; END $$"
            )
        )
        conn.execute(
            text(
                "CREATE TRIGGER refuse_outbox BEFORE INSERT ON ops.outbox "
                "FOR EACH ROW EXECUTE FUNCTION ops.refuse_outbox()"
            )
        )
    with Session(migrated_db.core) as session:
        with pytest.raises(Exception, match="outbox insert refused"):
            consumer.handle(session, discovered(posting_id, company))
            session.flush()
        session.rollback()
    assert facts_rows(migrated_db.core) == []


def _break_inserts(db: MigratedDb) -> None:
    with db.owner.begin() as conn:
        conn.execute(
            text(
                "CREATE FUNCTION core.refuse_facts() RETURNS trigger LANGUAGE plpgsql AS "
                "$$ BEGIN RAISE EXCEPTION 'facts insert refused'; END $$"
            )
        )
        conn.execute(
            text(
                "CREATE TRIGGER refuse_facts BEFORE INSERT ON core.posting_facts "
                "FOR EACH ROW EXECUTE FUNCTION core.refuse_facts()"
            )
        )


# ---------------------------------------------------------------- through Kafka and the runner


def _announce(ev: EventsEnv, posting_id: int, company: int) -> int:
    event_id = enqueue_commit(
        ev.core, DISCOVERED, posting_id, {"posting_id": posting_id, "company_id": company}
    )
    return event_id


def test_the_runner_classifies_a_relayed_event_and_marks_it_processed(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    posting_id, company = _posting(ev.db, "Senior Backend Engineer", SENIOR_BODY)
    event_id = _announce(ev, posting_id, company)
    assert ev.relay().published == 1
    runner = ev.runner(consumer.SPEC.name, consumer.SPEC.topics, consumer.SPEC.handler)
    step_until(runner, Outcome.PROCESSED)
    assert processed_ids(ev.core, consumer.SPEC.name) == [event_id]
    assert_row_equals(
        facts_row(ev.core, posting_id), expected_facts("Senior Backend Engineer", SENIOR_BODY)
    )
    assert len(classified_payloads(ev.core)) == 1


def test_delivering_the_same_event_twice_leaves_one_row_and_one_event(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    posting_id, company = _posting(ev.db, "Senior Backend Engineer", SENIOR_BODY)
    event_id = _announce(ev, posting_id, company)
    assert ev.relay().published == 1
    send_event(
        ev.bootstrap,
        ev.name(DISCOVERED),
        event_id=event_id,
        key=str(posting_id),
        fields={"posting_id": posting_id, "company_id": company},
    )
    runner = ev.runner(consumer.SPEC.name, consumer.SPEC.topics, consumer.SPEC.handler)
    outcomes = drain(runner, 2)
    assert sorted(outcomes) == sorted([Outcome.PROCESSED, Outcome.DUPLICATE])
    assert len(facts_rows(ev.core)) == 1
    assert len(classified_payloads(ev.core)) == 1


def test_an_event_for_a_missing_posting_counts_as_processed_not_dead_lettered(
    ev: EventsEnv,
) -> None:
    ev.ensure(DISCOVERED)
    event_id = _announce(ev, 555555, 1)
    assert ev.relay().published == 1
    runner = ev.runner(consumer.SPEC.name, consumer.SPEC.topics, consumer.SPEC.handler)
    step_until(runner, Outcome.PROCESSED)
    assert processed_ids(ev.core, consumer.SPEC.name) == [event_id]
    assert facts_rows(ev.core) == []
    assert classified_payloads(ev.core) == []
    assert read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED), deadline=3) == []


def test_a_failing_facts_insert_through_the_runner_leaves_no_trace_but_the_dead_letter(
    ev: EventsEnv,
) -> None:
    ev.ensure(DISCOVERED)
    posting_id, company = _posting(ev.db, "Senior Backend Engineer", SENIOR_BODY)
    _break_inserts(ev.db)
    _announce(ev, posting_id, company)
    assert ev.relay().published == 1
    runner = ev.runner(consumer.SPEC.name, consumer.SPEC.topics, consumer.SPEC.handler)
    step_until(runner, Outcome.DEAD_LETTERED)
    assert facts_rows(ev.core) == []
    assert classified_payloads(ev.core) == []
    assert processed_ids(ev.core, consumer.SPEC.name) == []
    assert scalar(ev.core, "SELECT count(*) FROM core.posting_facts") == 0
