"""Offline round trip: export the prompts, answer them elsewhere, import the answers."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from job_radar.classify.llm.prompt import input_hash
from job_radar.classify.llm.runner import export_prompts, import_answers, run_llm
from tests.classify.acceptance.consumer_support import facts_row, set_body
from tests.classify.acceptance.llm.support import (
    MODEL,
    SENIOR_BODY,
    SENIOR_QUOTE,
    STORED_VERSION,
    FakeModel,
    answer,
    classified_count,
    make_undecided,
    reclassify,
    row_without_clock,
    senior_answer,
)
from tests.conftest import MigratedDb

pytestmark = pytest.mark.integration


def read_lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def write_lines(path: Path, lines: list[dict[str, Any]]) -> None:
    path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", "utf-8")


def answers_for(exported: list[dict[str, Any]], raw: str) -> list[dict[str, Any]]:
    return [
        {"posting_id": x["posting_id"], "input_hash": x["input_hash"], "answer": raw}
        for x in exported
    ]


def test_each_export_line_holds_the_exact_messages_a_live_run_would_send(
    migrated_db: MigratedDb, tmp_path: Path
) -> None:
    a = make_undecided(migrated_db)
    b = make_undecided(migrated_db, "Backend Developer", "Own the queue service end to end.")
    events = classified_count(migrated_db.core)
    before = [row_without_clock(migrated_db, i) for i in (a, b)]
    target = tmp_path / "prompts.jsonl"
    assert export_prompts(migrated_db.core, target) == 2
    lines = read_lines(target)
    assert [set(x) for x in lines] == [{"posting_id", "input_hash", "messages"}] * 2
    assert sorted(x["posting_id"] for x in lines) == sorted([a, b])
    assert all(x["input_hash"] == input_hash(x["messages"]) for x in lines)
    assert [row_without_clock(migrated_db, i) for i in (a, b)] == before
    assert classified_count(migrated_db.core) == events
    live = FakeModel(senior_answer())
    run_llm(migrated_db.core, live, MODEL)

    def key(m: object) -> str:
        return json.dumps(m, sort_keys=True)

    assert sorted(map(key, live.calls)) == sorted(key(x["messages"]) for x in lines)


def test_export_respects_limit_and_leaves_out_what_needs_no_model(
    migrated_db: MigratedDb, tmp_path: Path
) -> None:
    for i in range(3):
        make_undecided(migrated_db, body=f"{SENIOR_BODY} Team {i}.")
    target = tmp_path / "some.jsonl"
    assert export_prompts(migrated_db.core, target, limit=2) == 2
    assert len(read_lines(target)) == 2
    run_llm(migrated_db.core, FakeModel(senior_answer()), MODEL)
    rest = tmp_path / "rest.jsonl"
    assert export_prompts(migrated_db.core, rest) == 0
    assert read_lines(rest) == []


def test_importing_the_exported_answers_gives_the_same_facts_as_a_live_run(
    migrated_db: MigratedDb, tmp_path: Path
) -> None:
    pid = make_undecided(migrated_db)
    target = tmp_path / "prompts.jsonl"
    export_prompts(migrated_db.core, target)
    raw = senior_answer()
    run_llm(migrated_db.core, FakeModel(raw), MODEL)
    live = row_without_clock(migrated_db, pid)
    with migrated_db.owner.begin() as conn:
        conn.execute(text("DELETE FROM core.posting_facts WHERE posting_id = :i"), {"i": pid})
    reclassify(migrated_db, pid, event_id=5)
    assert facts_row(migrated_db.core, pid)["method"] == "none"
    answers = tmp_path / "answers.jsonl"
    write_lines(answers, answers_for(read_lines(target), raw))
    counts = import_answers(migrated_db.core, answers, MODEL)
    assert counts.decided == 1
    assert row_without_clock(migrated_db, pid) == live


def test_import_records_the_model_that_answered_and_is_safe_to_repeat(
    migrated_db: MigratedDb, tmp_path: Path
) -> None:
    pid = make_undecided(migrated_db)
    target = tmp_path / "prompts.jsonl"
    export_prompts(migrated_db.core, target)
    answers = tmp_path / "answers.jsonl"
    write_lines(answers, answers_for(read_lines(target), senior_answer()))
    import_answers(migrated_db.core, answers, "claude-example-9")
    row = facts_row(migrated_db.core, pid)
    assert (row["method"], row["rules_version"]) == ("llm", "claude-example-9/llm-1")
    events = classified_count(migrated_db.core)
    again = import_answers(migrated_db.core, answers, "claude-example-9")
    assert again.decided == 0
    assert facts_row(migrated_db.core, pid) == row
    assert classified_count(migrated_db.core) == events


def test_an_answer_for_a_posting_edited_since_the_export_is_skipped(
    migrated_db: MigratedDb, tmp_path: Path
) -> None:
    pid = make_undecided(migrated_db)
    target = tmp_path / "prompts.jsonl"
    export_prompts(migrated_db.core, target)
    set_body(migrated_db.owner, pid, SENIOR_BODY + "\nWe now also have a dog.")
    reclassify(migrated_db, pid)
    before = row_without_clock(migrated_db, pid)
    answers = tmp_path / "answers.jsonl"
    write_lines(answers, answers_for(read_lines(target), senior_answer()))
    counts = import_answers(migrated_db.core, answers, MODEL)
    assert (counts.decided, counts.skipped) == (0, 1)
    assert row_without_clock(migrated_db, pid) == before


def test_a_line_for_a_missing_posting_or_one_that_needs_no_model_is_skipped(
    migrated_db: MigratedDb, tmp_path: Path
) -> None:
    pid = make_undecided(migrated_db)
    target = tmp_path / "prompts.jsonl"
    export_prompts(migrated_db.core, target)
    (line,) = read_lines(target)
    run_llm(migrated_db.core, FakeModel(senior_answer()), MODEL)
    done = row_without_clock(migrated_db, pid)
    ghost = {**line, "posting_id": pid + 1000}
    answers = tmp_path / "answers.jsonl"
    write_lines(answers, answers_for([line, ghost], answer(role_family="data")))
    counts = import_answers(migrated_db.core, answers, "other-model-2")
    assert (counts.decided, counts.skipped) == (0, 2)
    assert row_without_clock(migrated_db, pid) == done


def test_imported_answers_get_the_same_checks_as_live_ones(
    migrated_db: MigratedDb, tmp_path: Path
) -> None:
    good = make_undecided(migrated_db)
    invented = make_undecided(migrated_db, body=f"{SENIOR_BODY} Second.")
    garbage = make_undecided(migrated_db, body=f"{SENIOR_BODY} Third.")
    target = tmp_path / "prompts.jsonl"
    export_prompts(migrated_db.core, target)
    by_id = {x["posting_id"]: x for x in read_lines(target)}
    raws = {
        good: senior_answer(SENIOR_QUOTE),
        invented: senior_answer("own the architecture and run the whole company"),
        garbage: "Sure! The posting looks senior to me.",
    }
    answers = tmp_path / "answers.jsonl"
    write_lines(
        answers,
        [{**by_id[i], "answer": raw} for i, raw in raws.items()],
    )
    before_garbage = row_without_clock(migrated_db, garbage)
    counts = import_answers(migrated_db.core, answers, MODEL)
    assert (counts.decided, counts.undecided, counts.rejected) == (1, 1, 1)
    assert facts_row(migrated_db.core, good)["seniority"] == "senior"
    row = facts_row(migrated_db.core, invented)
    assert (row["method"], row["seniority"], row["rules_version"]) == (
        "none",
        "unknown",
        STORED_VERSION,
    )
    assert row_without_clock(migrated_db, garbage) == before_garbage
