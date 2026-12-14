"""The classifier consumer must not undo what the language model decided."""

import pytest

from job_radar.classify.llm.runner import run_llm
from tests.classify.acceptance.consumer_support import add_posting, facts_row, set_body
from tests.classify.acceptance.llm.support import (
    MODEL,
    SENIOR_BODY,
    FakeModel,
    classified_count,
    make_undecided,
    reclassify,
    row_without_clock,
    senior_answer,
)
from tests.conftest import MigratedDb

pytestmark = pytest.mark.integration


def decided_by_llm(db: MigratedDb) -> int:
    pid = make_undecided(db)
    run_llm(db.core, FakeModel(senior_answer()), MODEL)
    assert facts_row(db.core, pid)["method"] == "llm"
    return pid


def test_a_repeated_event_keeps_the_llm_facts_and_announces_nothing(
    migrated_db: MigratedDb,
) -> None:
    pid = decided_by_llm(migrated_db)
    snapshot = facts_row(migrated_db.core, pid)
    events = classified_count(migrated_db.core)
    reclassify(migrated_db, pid)
    reclassify(migrated_db, pid, event_id=3)
    assert facts_row(migrated_db.core, pid) == snapshot  # including classified_at
    assert classified_count(migrated_db.core) == events


def test_text_added_after_the_evidence_keeps_the_llm_facts(migrated_db: MigratedDb) -> None:
    pid = decided_by_llm(migrated_db)
    before = row_without_clock(migrated_db, pid)
    events = classified_count(migrated_db.core)
    set_body(migrated_db.owner, pid, SENIOR_BODY + "\nOffice dogs are welcome.")
    reclassify(migrated_db, pid)
    assert row_without_clock(migrated_db, pid) == before
    assert classified_count(migrated_db.core) == events


@pytest.mark.parametrize(
    "new_body",
    [
        "Welcome! " + SENIOR_BODY,
        "You will own the architecture of the platform and guide other engineers.",
        "",
    ],
    ids=["offsets-shifted", "evidence-reworded", "body-emptied"],
)
def test_evidence_that_no_longer_sits_at_its_offsets_puts_the_posting_back_in_the_queue(
    migrated_db: MigratedDb, new_body: str
) -> None:
    pid = decided_by_llm(migrated_db)
    events = classified_count(migrated_db.core)
    set_body(migrated_db.owner, pid, new_body)
    reclassify(migrated_db, pid)
    row = facts_row(migrated_db.core, pid)
    assert (row["method"], row["rules_version"], row["seniority"]) == ("none", "rules-1", "unknown")
    assert classified_count(migrated_db.core) == events + 1


def test_rules_that_now_decide_always_win_over_the_llm_facts(migrated_db: MigratedDb) -> None:
    pid = decided_by_llm(migrated_db)
    set_body(migrated_db.owner, pid, SENIOR_BODY + "\nRequired: 3+ years of experience in Python.")
    reclassify(migrated_db, pid)
    row = facts_row(migrated_db.core, pid)
    assert (row["method"], row["rules_version"], row["min_years"]) == ("rules", "rules-1", 3)


def test_a_posting_the_rules_decide_on_first_sight_is_never_touched_by_the_llm_stage(
    migrated_db: MigratedDb,
) -> None:
    pid = add_posting(migrated_db.owner, "Senior Backend Engineer", "5+ years of experience.")
    reclassify(migrated_db, pid, event_id=1)
    model = FakeModel(senior_answer())
    counts = run_llm(migrated_db.core, model, MODEL)
    assert model.calls == []
    assert counts.decided == 0
    assert facts_row(migrated_db.core, pid)["method"] == "rules"
