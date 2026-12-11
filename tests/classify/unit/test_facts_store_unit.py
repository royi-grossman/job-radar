"""The facts table: saving, change detection and reading back (needs Postgres)."""

import time

from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.classify.api import Evidence, Facts, Field, Method, RoleFamily, Seniority
from job_radar.classify.store import load_facts, load_posting, load_stored_posting, save_facts
from tests.conftest import MigratedDb

FACTS = Facts(
    RoleFamily.BACKEND,
    3,
    Seniority.MID,
    Method.RULES,
    (Evidence("min_years", Field.BODY, 4, 12, "3+ years"),),
    "rules-1",
)


def _posting(db: MigratedDb, title: str = "Backend Engineer") -> int:
    with db.owner.begin() as conn:
        company = conn.execute(
            text("INSERT INTO core.company (name) VALUES ('Acme') RETURNING id")
        ).scalar_one()
        return int(
            conn.execute(
                text(
                    "INSERT INTO core.posting (company_id, title, url, body_text) "
                    "VALUES (:c, :t, 'https://x.test/1', 'body') RETURNING id"
                ),
                {"c": company, "t": title},
            ).scalar_one()
        )


def _classified_at(db: MigratedDb, posting_id: int) -> object:
    with db.owner.connect() as conn:
        return conn.execute(
            text("SELECT classified_at FROM core.posting_facts WHERE posting_id = :p"),
            {"p": posting_id},
        ).scalar_one()


def test_load_posting_reads_title_body_and_company(migrated_db: MigratedDb) -> None:
    posting_id = _posting(migrated_db)
    with Session(migrated_db.core) as session:
        stored = load_stored_posting(session, posting_id)
        plain = load_posting(session, posting_id)
        assert load_posting(session, posting_id + 1) is None
    assert stored is not None
    assert stored.posting.title == "Backend Engineer"
    assert stored.posting.body_text == "body"
    assert stored.company_id is not None
    assert plain == stored.posting


def test_save_reports_new_then_unchanged_then_changed(migrated_db: MigratedDb) -> None:
    posting_id = _posting(migrated_db)
    with Session(migrated_db.core) as session, session.begin():
        assert save_facts(session, posting_id, FACTS) is True
    first = _classified_at(migrated_db, posting_id)
    time.sleep(0.01)
    with Session(migrated_db.core) as session, session.begin():
        assert save_facts(session, posting_id, FACTS) is False
    assert _classified_at(migrated_db, posting_id) == first
    other = Facts(RoleFamily.BACKEND, 5, Seniority.SENIOR, Method.RULES, FACTS.evidence, "rules-1")
    with Session(migrated_db.core) as session, session.begin():
        assert save_facts(session, posting_id, other) is True
    assert _classified_at(migrated_db, posting_id) != first


def test_an_evidence_only_difference_counts_as_a_change(migrated_db: MigratedDb) -> None:
    posting_id = _posting(migrated_db)
    with Session(migrated_db.core) as session, session.begin():
        save_facts(session, posting_id, FACTS)
    moved = Facts(
        FACTS.role_family,
        FACTS.min_years,
        FACTS.seniority,
        FACTS.method,
        (Evidence("min_years", Field.BODY, 10, 18, "3+ years"),),
        FACTS.version,
    )
    with Session(migrated_db.core) as session, session.begin():
        assert save_facts(session, posting_id, moved) is True
    with Session(migrated_db.core) as session:
        assert load_facts(session, posting_id) == moved


def test_evidence_round_trips_and_none_years_are_kept(migrated_db: MigratedDb) -> None:
    posting_id = _posting(migrated_db)
    facts = Facts(
        RoleFamily.UNKNOWN, None, Seniority.UNKNOWN, Method.NONE, FACTS.evidence, "rules-1"
    )
    with Session(migrated_db.core) as session, session.begin():
        save_facts(session, posting_id, facts)
    with Session(migrated_db.core) as session:
        assert load_facts(session, posting_id) == facts
        assert load_facts(session, posting_id + 1) is None
