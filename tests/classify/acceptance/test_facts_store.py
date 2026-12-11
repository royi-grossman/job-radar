"""Reading postings and saving facts: change detection, timestamps, evidence round trip."""

from dataclasses import replace

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.classify import store
from job_radar.classify.api import (
    Facts,
    Method,
    PostingForClassify,
    RoleFamily,
    Seniority,
)
from tests.classify.acceptance.consumer_support import (
    add_posting,
    assert_row_equals,
    expected_facts,
    facts_row,
    facts_rows,
)
from tests.conftest import MigratedDb

pytestmark = pytest.mark.integration

HEBREW_TITLE = "מפתח/ת Full Stack"
HEBREW_BODY = "עד שנתיים ניסיון בפיתוח"


def _save(db: MigratedDb, posting_id: int, facts: Facts) -> bool:
    with Session(db.core) as session:
        changed = store.save_facts(session, posting_id, facts)
        session.commit()
    return changed


def test_load_posting_returns_title_and_body(migrated_db: MigratedDb) -> None:
    posting_id = add_posting(migrated_db.owner, "Senior Backend Engineer", "5+ years of Python")
    with Session(migrated_db.core) as session:
        loaded = store.load_posting(session, posting_id)
    assert loaded == PostingForClassify(
        title="Senior Backend Engineer", body_text="5+ years of Python"
    )


def test_load_posting_keeps_hebrew_and_an_empty_body(migrated_db: MigratedDb) -> None:
    hebrew = add_posting(migrated_db.owner, HEBREW_TITLE, HEBREW_BODY)
    empty = add_posting(migrated_db.owner, "QA Engineer")
    with Session(migrated_db.core) as session:
        assert store.load_posting(session, hebrew) == PostingForClassify(HEBREW_TITLE, HEBREW_BODY)
        assert store.load_posting(session, empty) == PostingForClassify("QA Engineer", "")


def test_load_posting_of_an_unknown_id_is_none(migrated_db: MigratedDb) -> None:
    with Session(migrated_db.core) as session:
        assert store.load_posting(session, 424242) is None


def test_the_first_save_inserts_one_row_equal_to_the_facts(migrated_db: MigratedDb) -> None:
    posting_id = add_posting(migrated_db.owner, "Senior Backend Engineer")
    facts = expected_facts("Senior Backend Engineer", "5+ years of experience in Python.")
    assert _save(migrated_db, posting_id, facts) is True
    (row,) = facts_rows(migrated_db.core)
    assert row["posting_id"] == posting_id
    assert_row_equals(row, facts)


def test_saving_the_same_facts_again_reports_no_change_and_keeps_the_timestamp(
    migrated_db: MigratedDb,
) -> None:
    posting_id = add_posting(migrated_db.owner, "Senior Backend Engineer")
    facts = expected_facts("Senior Backend Engineer", "5+ years of experience in Python.")
    _save(migrated_db, posting_id, facts)
    stamp = facts_row(migrated_db.core, posting_id)["classified_at"]
    assert _save(migrated_db, posting_id, facts) is False
    assert len(facts_rows(migrated_db.core)) == 1
    assert facts_row(migrated_db.core, posting_id)["classified_at"] == stamp


@pytest.mark.parametrize(
    "change",
    [
        {"role_family": RoleFamily.FRONTEND},
        {"min_years": 7},
        {"min_years": None},
        {"seniority": Seniority.MID},
        {"method": Method.LLM},
        {"version": "rules-2"},
    ],
)
def test_a_change_in_any_one_fact_updates_the_row_and_moves_the_timestamp(
    migrated_db: MigratedDb, change: dict[str, object]
) -> None:
    posting_id = add_posting(migrated_db.owner, "Senior Backend Engineer")
    facts = expected_facts("Senior Backend Engineer", "5+ years of experience in Python.")
    _save(migrated_db, posting_id, facts)
    before = facts_row(migrated_db.core, posting_id)["classified_at"]
    changed = replace(facts, **change)  # type: ignore[arg-type]
    assert _save(migrated_db, posting_id, changed) is True
    assert len(facts_rows(migrated_db.core)) == 1
    row = facts_row(migrated_db.core, posting_id)
    assert_row_equals(row, changed)
    assert row["classified_at"] > before


def test_unknown_facts_are_stored_with_method_none_and_their_evidence(
    migrated_db: MigratedDb,
) -> None:
    posting_id = add_posting(migrated_db.owner, "Backend Developer", "We build services.")
    facts = expected_facts("Backend Developer", "We build services.")
    assert facts.method is Method.NONE
    assert facts.evidence  # the family found in the title is kept
    assert _save(migrated_db, posting_id, facts) is True
    row = facts_row(migrated_db.core, posting_id)
    assert row["method"] == "none"
    assert_row_equals(row, facts)


@pytest.mark.parametrize(
    ("title", "body"),
    [
        ("Senior Backend Engineer", "You will mentor juniors.\n5+ years of experience in Python."),
        (HEBREW_TITLE, HEBREW_BODY),
        ("Junior   Data\u00a0Engineer", "Entry level.\r\n0-2 years   of experience"),
        ("R&D Engineer", ""),
    ],
)
def test_evidence_round_trips_through_the_table(
    migrated_db: MigratedDb, title: str, body: str
) -> None:
    posting_id = add_posting(migrated_db.owner, title, body)
    facts = expected_facts(title, body)
    _save(migrated_db, posting_id, facts)
    row = facts_row(migrated_db.core, posting_id)
    with migrated_db.owner.connect() as conn:
        kind = conn.execute(
            text("SELECT jsonb_typeof(evidence) FROM core.posting_facts")
        ).scalar_one()
    assert kind == "array"
    assert_row_equals(row, facts)
    assert all(set(item) == {"fact", "field", "start", "end", "text"} for item in row["evidence"])


def test_each_posting_has_its_own_row(migrated_db: MigratedDb) -> None:
    a = add_posting(migrated_db.owner, "Senior Backend Engineer")
    b = add_posting(migrated_db.owner, "QA Engineer")
    _save(migrated_db, a, expected_facts("Senior Backend Engineer", ""))
    _save(migrated_db, b, expected_facts("QA Engineer", ""))
    assert [r["posting_id"] for r in facts_rows(migrated_db.core)] == [a, b]
