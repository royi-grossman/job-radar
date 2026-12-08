"""Source rows: one batched upsert, first_seen_at never moves (D-015)."""

from datetime import timedelta

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from job_radar.db.api import SourceRun
from job_radar.postings.api import PollResponse, record_poll
from job_radar.rawstore.api import LocalRawStore
from tests.postings.unit.helpers import T0, fixture_bytes, job, make_board, ok, source_rows

T1 = T0 + timedelta(hours=1)


def test_fixture_inserts_one_row_per_job_with_payload(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    body = fixture_bytes("greenhouse_jobs.json")
    summary = record_poll(session, raw_store, board.id, PollResponse(200, body), T0)
    rows = source_rows(session)
    assert sorted(rows) == ["1001", "1002", "1004"]
    assert summary.new == 3
    row = rows["1001"]
    assert (row.source_key, row.board_id, row.title) == (
        "greenhouse",
        board.id,
        "Junior Backend Engineer",
    )
    assert (row.first_seen_at, row.last_seen_at, row.missed_runs) == (T0, T0, 0)
    assert row.payload["external_id"] == "1001"
    assert row.payload["ats"] == "greenhouse"
    assert row.payload["published_at"] == "2026-07-06T16:59:11+00:00"


def test_second_identical_poll_changes_nothing_but_last_seen_at(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T0)
    summary = record_poll(session, raw_store, board.id, ok(job(1), job(2)), T1)
    rows = source_rows(session)
    assert (summary.new, summary.changed) == (0, 0)
    assert len(rows) == 2
    assert {(r.first_seen_at, r.last_seen_at) for r in rows.values()} == {(T0, T1)}


def test_changed_title_is_counted_and_first_seen_stays(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T0)
    summary = record_poll(session, raw_store, board.id, ok(job(1, "Senior Engineer"), job(2)), T1)
    rows = source_rows(session)
    assert (summary.new, summary.changed) == (0, 1)
    assert rows["1"].title == "Senior Engineer"
    assert rows["1"].payload["title"] == "Senior Engineer"
    assert rows["1"].first_seen_at == T0


def test_duplicate_external_ids_keep_the_first(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    summary = record_poll(
        session, raw_store, board.id, ok(job(1, "First"), job(1, "Second"), job(2)), T0
    )
    rows = source_rows(session)
    assert (summary.new, len(rows), rows["1"].title) == (2, 2, "First")


def test_invalid_body_writes_no_source_rows_and_fails_the_run(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1)), T0)
    summary = record_poll(session, raw_store, board.id, PollResponse(200, b"not json"), T1)
    run = session.get(SourceRun, summary.run_id)
    assert run is not None
    assert (summary.status.value, run.error) == ("failed", "payload is not valid JSON")
    assert source_rows(session)["1"].last_seen_at == T0


def test_five_hundred_postings_use_few_statements(
    migrated_db_engine: Engine, session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    statements: list[str] = []

    def count(*args: object) -> None:
        statements.append(str(args[2]))

    body = ok(*(job(i) for i in range(500)))
    event.listen(migrated_db_engine, "before_cursor_execute", count)
    try:
        summary = record_poll(session, raw_store, board.id, body, T0)
    finally:
        event.remove(migrated_db_engine, "before_cursor_execute", count)
    assert summary.new == 500
    assert len(statements) <= 20
