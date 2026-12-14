"""The language model stage against a database: live runs, export and import, the consumer."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar import cli
from job_radar.classify.consumer import handle
from job_radar.classify.llm.api import (
    LlmFailed,
    LlmUnavailable,
    build_messages,
    export_prompts,
    import_answers,
    run_llm,
)
from job_radar.classify.models import Facts, Method, PostingForClassify
from job_radar.classify.normalise import normalise_posting
from job_radar.classify.store import load_facts
from job_radar.events.api import Event, Topic
from tests.classify.unit.llm.support import UNDECIDED_BODY, answer
from tests.conftest import MigratedDb

pytestmark = pytest.mark.integration

MODEL = "test-model"
TITLE = "Engineer"
BODY = UNDECIDED_BODY + "\nFour years in the field is what we usually see."
QUOTES = {
    "role_family": "Engineer",
    "seniority": "own services end to end",
    "min_years": "Four years in the field",
}


def good(**overrides: Any) -> str:
    return answer(role_family="backend", quotes=QUOTES, **overrides)


def add(db: MigratedDb, title: str = TITLE, body: str = BODY, *, closed: bool = False) -> int:
    with db.owner.begin() as conn:
        posting_id = int(
            conn.execute(
                text(
                    "INSERT INTO core.posting (title, url, body_text, closed_at) "
                    "VALUES (:t, 'https://x.test/1', :b, "
                    "CASE WHEN :c THEN now() END) RETURNING id"
                ),
                {"t": title, "b": body, "c": closed},
            ).scalar_one()
        )
    with Session(db.core) as session, session.begin():
        handle(session, _event(posting_id))
    return posting_id


def _event(posting_id: int) -> Event:
    return Event(1, Topic.POSTING_DISCOVERED, str(posting_id), {"posting_id": posting_id}, 0, False)


def stored(db: MigratedDb, posting_id: int) -> Facts | None:
    with Session(db.core) as session:
        return load_facts(session, posting_id)


def classified_events(db: MigratedDb) -> int:
    with db.owner.connect() as conn:
        return int(
            conn.execute(
                text("SELECT count(*) FROM ops.outbox WHERE topic = 'posting.classified'")
            ).scalar_one()
        )


def test_the_rules_leave_the_posting_undecided(migrated_db: MigratedDb) -> None:
    posting_id = add(migrated_db)
    facts = stored(migrated_db, posting_id)
    assert facts is not None
    assert facts.method is Method.NONE


def test_a_live_run_saves_llm_facts_and_announces_once(migrated_db: MigratedDb) -> None:
    posting_id = add(migrated_db)
    before = classified_events(migrated_db)
    counts = run_llm(migrated_db.core, lambda _m: good(), MODEL)
    assert (counts.decided, counts.undecided, counts.rejected, counts.failed) == (1, 0, 0, 0)
    facts = stored(migrated_db, posting_id)
    assert facts is not None
    assert facts.method is Method.LLM
    assert facts.version == f"{MODEL}/llm-1"
    assert classified_events(migrated_db) == before + 1
    again = run_llm(migrated_db.core, lambda _m: pytest.fail("asked again"), MODEL)
    assert again.decided == 0
    assert classified_events(migrated_db) == before + 1


def test_the_model_sees_only_the_cleaned_posting(migrated_db: MigratedDb) -> None:
    add(migrated_db, body=BODY + "\nMail hr@example.com")
    seen: list[list[dict[str, str]]] = []

    def complete(messages: list[dict[str, str]]) -> str:
        seen.append(messages)
        return good()

    run_llm(migrated_db.core, complete, MODEL)
    (messages,) = seen
    assert "hr@example.com" not in json.dumps(messages)


def test_an_undecided_answer_keeps_the_row_but_is_not_asked_again(migrated_db: MigratedDb) -> None:
    posting_id = add(migrated_db)
    nothing = answer(
        role_family="unknown",
        seniority="unknown",
        min_years=None,
        quotes={"role_family": None, "seniority": None, "min_years": None},
    )
    events = classified_events(migrated_db)
    counts = run_llm(migrated_db.core, lambda _m: nothing, MODEL)
    assert counts.undecided == 1
    facts = stored(migrated_db, posting_id)
    assert facts is not None
    assert (facts.method, facts.version) == (Method.NONE, f"{MODEL}/llm-1")
    assert classified_events(migrated_db) == events
    run_llm(migrated_db.core, lambda _m: pytest.fail("asked again"), MODEL)
    # A different model gets its turn.
    again = run_llm(migrated_db.core, lambda _m: good(), "other-model")
    assert again.decided == 1


def test_a_rejected_answer_leaves_the_posting_unchanged(migrated_db: MigratedDb) -> None:
    posting_id = add(migrated_db)
    before = stored(migrated_db, posting_id)
    counts = run_llm(migrated_db.core, lambda _m: "not json", MODEL)
    assert counts.rejected == 1
    assert stored(migrated_db, posting_id) == before


def test_a_failed_request_is_counted_and_the_run_goes_on(migrated_db: MigratedDb) -> None:
    first = add(migrated_db)
    second = add(migrated_db)

    calls: list[int] = []

    def complete(_m: list[dict[str, str]]) -> str:
        calls.append(1)
        if len(calls) == 1:
            raise LlmFailed("HTTP 500")
        return good()

    counts = run_llm(migrated_db.core, complete, MODEL)
    assert (counts.failed, counts.decided) == (1, 1)
    methods = []
    for posting_id in (first, second):
        facts = stored(migrated_db, posting_id)
        assert facts is not None
        methods.append(facts.method.value)
    assert sorted(methods) == ["llm", "none"]


def test_an_unavailable_provider_stops_the_run_and_keeps_what_was_saved(
    migrated_db: MigratedDb,
) -> None:
    add(migrated_db)
    add(migrated_db)
    calls: list[int] = []

    def complete(_m: list[dict[str, str]]) -> str:
        calls.append(1)
        if len(calls) == 2:
            raise LlmUnavailable("no access")
        return good()

    from job_radar.classify.llm.api import LlmCounts

    counts = LlmCounts()
    with pytest.raises(LlmUnavailable):
        run_llm(migrated_db.core, complete, MODEL, counts=counts)
    assert counts.decided == 1


def test_closed_postings_and_decided_postings_are_left_alone(migrated_db: MigratedDb) -> None:
    add(migrated_db, closed=True)
    add(migrated_db, "Senior Backend Engineer")
    counts = run_llm(migrated_db.core, lambda _m: pytest.fail("asked"), MODEL)
    assert counts.decided == counts.undecided == counts.rejected == counts.failed == 0


def test_the_limit_caps_the_postings_asked(migrated_db: MigratedDb) -> None:
    for _ in range(3):
        add(migrated_db)
    counts = run_llm(migrated_db.core, lambda _m: good(), MODEL, limit=2)
    assert counts.decided == 2


def test_no_model_call_happens_inside_a_transaction(migrated_db: MigratedDb) -> None:
    add(migrated_db)

    def complete(_m: list[dict[str, str]]) -> str:
        with migrated_db.owner.connect() as conn:
            waiting = conn.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE state = 'idle in transaction' AND datname = current_database()"
                )
            ).scalar_one()
        assert waiting == 0
        return good()

    assert run_llm(migrated_db.core, complete, MODEL).decided == 1


def test_export_then_import_gives_the_same_facts_as_a_live_run(
    migrated_db: MigratedDb, tmp_path: Path
) -> None:
    posting_id = add(migrated_db)
    file = tmp_path / "prompts.jsonl"
    assert export_prompts(migrated_db.core, file) == 1
    (line,) = file.read_text(encoding="utf-8").splitlines()
    item = json.loads(line)
    normalised = normalise_posting(PostingForClassify(TITLE, BODY))
    assert item["messages"] == build_messages(normalised)
    assert item["posting_id"] == posting_id
    answers = tmp_path / "answers.jsonl"
    answers.write_text(
        json.dumps({"posting_id": posting_id, "input_hash": item["input_hash"], "answer": good()})
        + "\n",
        encoding="utf-8",
    )
    counts = import_answers(migrated_db.core, answers, MODEL)
    assert counts.decided == 1
    imported = stored(migrated_db, posting_id)

    other = add(migrated_db)
    run_llm(migrated_db.core, lambda _m: good(), MODEL, limit=1)
    live = stored(migrated_db, other)
    assert live is not None
    assert imported is not None
    assert live.method is imported.method is Method.LLM
    assert live.evidence == imported.evidence


def test_import_skips_a_stale_hash_and_unneeded_postings(
    migrated_db: MigratedDb, tmp_path: Path
) -> None:
    posting_id = add(migrated_db)
    done = add(migrated_db, "Senior Backend Engineer")
    answers = tmp_path / "a.jsonl"
    lines = [
        {"posting_id": posting_id, "input_hash": "stale", "answer": good()},
        {"posting_id": done, "input_hash": "x", "answer": good()},
        {"posting_id": 99999, "input_hash": "x", "answer": good()},
    ]
    answers.write_text("\n".join(json.dumps(i) for i in lines) + "\nnot json\n", encoding="utf-8")
    counts = import_answers(migrated_db.core, answers, MODEL)
    assert counts.skipped == 3
    assert counts.rejected == 1
    assert counts.decided == 0
    facts = stored(migrated_db, posting_id)
    assert facts is not None
    assert facts.method is Method.NONE


def test_the_consumer_keeps_llm_facts_while_their_quotes_hold(migrated_db: MigratedDb) -> None:
    posting_id = add(migrated_db)
    run_llm(migrated_db.core, lambda _m: good(), MODEL)
    events = classified_events(migrated_db)
    kept = stored(migrated_db, posting_id)
    for _ in range(2):
        with Session(migrated_db.core) as session, session.begin():
            handle(session, _event(posting_id))
    assert stored(migrated_db, posting_id) == kept
    assert classified_events(migrated_db) == events


def test_the_consumer_drops_llm_facts_when_a_quote_moved(migrated_db: MigratedDb) -> None:
    posting_id = add(migrated_db)
    run_llm(migrated_db.core, lambda _m: good(), MODEL)
    events = classified_events(migrated_db)
    with migrated_db.owner.begin() as conn:
        conn.execute(
            text("UPDATE core.posting SET body_text = :b WHERE id = :i"),
            {"b": "Intro line added.\n" + BODY, "i": posting_id},
        )
    with Session(migrated_db.core) as session, session.begin():
        handle(session, _event(posting_id))
    facts = stored(migrated_db, posting_id)
    assert facts is not None
    assert (facts.method, facts.version) == (Method.NONE, "rules-1")
    assert classified_events(migrated_db) == events + 1


def test_a_second_identical_event_after_an_undecided_answer_changes_nothing(
    migrated_db: MigratedDb,
) -> None:
    posting_id = add(migrated_db)
    nothing = answer(
        role_family="unknown",
        seniority="unknown",
        min_years=None,
        quotes={"role_family": None, "seniority": None, "min_years": None},
    )
    run_llm(migrated_db.core, lambda _m: nothing, MODEL)
    with Session(migrated_db.core) as session, session.begin():
        handle(session, _event(posting_id))
    events = classified_events(migrated_db)
    facts = stored(migrated_db, posting_id)
    assert facts is not None
    assert facts.version == "rules-1"
    with Session(migrated_db.core) as session, session.begin():
        handle(session, _event(posting_id))
    assert classified_events(migrated_db) == events
    assert stored(migrated_db, posting_id) == facts


def test_a_posting_that_changed_during_the_call_is_skipped(migrated_db: MigratedDb) -> None:
    posting_id = add(migrated_db)

    def complete(_m: list[dict[str, str]]) -> str:
        with migrated_db.owner.begin() as conn:
            conn.execute(
                text("UPDATE core.posting SET body_text = body_text || ' Extra.' WHERE id = :i"),
                {"i": posting_id},
            )
        return good()

    counts = run_llm(migrated_db.core, complete, MODEL)
    assert (counts.skipped, counts.decided) == (1, 0)
    facts = stored(migrated_db, posting_id)
    assert facts is not None
    assert facts.method is Method.NONE


def test_rules_that_now_decide_win_over_llm_facts(migrated_db: MigratedDb) -> None:
    posting_id = add(migrated_db)
    run_llm(migrated_db.core, lambda _m: good(), MODEL)
    with migrated_db.owner.begin() as conn:
        conn.execute(
            text("UPDATE core.posting SET title = 'Senior Backend Engineer' WHERE id = :i"),
            {"i": posting_id},
        )
    with Session(migrated_db.core) as session, session.begin():
        handle(session, _event(posting_id))
    facts = stored(migrated_db, posting_id)
    assert facts is not None
    assert (facts.method, facts.version) == (Method.RULES, "rules-1")


def test_the_command_without_settings_exits_2_and_sends_nothing(
    migrated_db: MigratedDb,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(
        "RADAR_DB_CORE_URL", migrated_db.core.url.render_as_string(hide_password=False)
    )
    for name in ("RADAR_LLM_BASE_URL", "RADAR_LLM_MODEL", "RADAR_LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert cli.main(["classify-llm"]) == 2
    assert "RADAR_LLM_BASE_URL" in capsys.readouterr().err


def test_the_command_exports_and_imports_without_a_key(
    migrated_db: MigratedDb,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setenv(
        "RADAR_DB_CORE_URL", migrated_db.core.url.render_as_string(hide_password=False)
    )
    for name in ("RADAR_LLM_BASE_URL", "RADAR_LLM_MODEL", "RADAR_LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    posting_id = add(migrated_db)
    file = tmp_path / "p.jsonl"
    assert cli.main(["classify-llm", "--export", str(file)]) == 0
    item = json.loads(file.read_text(encoding="utf-8").splitlines()[0])
    answers = tmp_path / "a.jsonl"
    answers.write_text(
        json.dumps({"posting_id": posting_id, "input_hash": item["input_hash"], "answer": good()}),
        encoding="utf-8",
    )
    assert cli.main(["classify-llm", "--import", str(answers)]) == 2
    assert cli.main(["classify-llm", "--import", str(answers), "--model", MODEL]) == 0
    assert "decided=1" in capsys.readouterr().out
    facts = stored(migrated_db, posting_id)
    assert facts is not None
    assert facts.method is Method.LLM
