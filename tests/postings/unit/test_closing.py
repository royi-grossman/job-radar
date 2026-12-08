"""Closing after two missed polls, reopening, empty feeds and 304 (D-016)."""

from datetime import timedelta

from sqlalchemy.orm import Session

from job_radar.db.api import SourceRun
from job_radar.postings.api import PollResponse, record_poll
from job_radar.rawstore.api import LocalRawStore
from tests.postings.unit.helpers import T0, job, make_board, ok, source_rows

T1 = T0 + timedelta(hours=1)
T2 = T0 + timedelta(hours=2)
T3 = T0 + timedelta(hours=3)


def test_missing_from_one_poll_keeps_the_row_open(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T0)
    summary = record_poll(session, raw_store, board.id, ok(job(1)), T1)
    rows = source_rows(session)
    assert summary.closed == 0
    assert (rows["2"].missed_runs, rows["2"].closed_at) == (1, None)
    assert (rows["1"].missed_runs, rows["1"].last_seen_at) == (0, T1)


def test_missing_from_two_polls_in_a_row_closes_the_row(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T0)
    record_poll(session, raw_store, board.id, ok(job(1)), T1)
    summary = record_poll(session, raw_store, board.id, ok(job(1)), T2)
    rows = source_rows(session)
    run = session.get(SourceRun, summary.run_id)
    assert run is not None
    assert (summary.closed, run.items_closed) == (1, 1)
    assert (rows["2"].closed_at, rows["2"].missed_runs) == (T2, 2)
    assert rows["1"].closed_at is None


def test_a_poll_that_sees_the_row_again_resets_the_miss_counter(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T0)
    record_poll(session, raw_store, board.id, ok(job(1)), T1)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T2)
    record_poll(session, raw_store, board.id, ok(job(1)), T3)
    row = source_rows(session)["2"]
    assert (row.missed_runs, row.closed_at) == (1, None)


def test_closed_row_that_comes_back_is_reopened_and_counted_as_changed(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T0)
    record_poll(session, raw_store, board.id, ok(job(1)), T1)
    record_poll(session, raw_store, board.id, ok(job(1)), T2)
    summary = record_poll(session, raw_store, board.id, ok(job(1), job(2)), T3)
    row = source_rows(session)["2"]
    assert (summary.new, summary.changed) == (0, 1)
    assert (row.closed_at, row.missed_runs, row.first_seen_at, row.last_seen_at) == (
        None,
        0,
        T0,
        T3,
    )


def test_empty_feed_counts_a_miss_for_every_open_row(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T0)
    summary = record_poll(session, raw_store, board.id, ok(), T1)
    assert (summary.status.value, summary.new, summary.closed) == ("ok", 0, 0)
    assert {r.missed_runs for r in source_rows(session).values()} == {1}
    record_poll(session, raw_store, board.id, ok(), T2)
    assert {r.closed_at for r in source_rows(session).values()} == {T2}


def test_closing_only_looks_at_the_polled_board(session: Session, raw_store: LocalRawStore) -> None:
    first = make_board(session, token="first")
    second = make_board(session, token="second")
    record_poll(session, raw_store, first.id, ok(job(1)), T0)
    record_poll(session, raw_store, second.id, ok(job(2)), T0)
    record_poll(session, raw_store, second.id, ok(job(2)), T1)
    record_poll(session, raw_store, second.id, ok(job(2)), T2)
    rows = source_rows(session)
    assert (rows["1"].missed_runs, rows["1"].closed_at) == (0, None)


def test_304_keeps_seen_rows_open_and_moves_missing_ones_toward_closing(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T0)
    record_poll(session, raw_store, board.id, ok(job(1)), T1)  # row 2 missed once
    summary = record_poll(session, raw_store, board.id, PollResponse(http_status=304), T2)
    rows = source_rows(session)
    assert (summary.status.value, summary.new, summary.changed, summary.closed) == (
        "not_modified",
        0,
        0,
        1,
    )
    assert (rows["1"].missed_runs, rows["1"].last_seen_at, rows["1"].closed_at) == (0, T2, None)
    assert (rows["2"].missed_runs, rows["2"].closed_at) == (2, T2)


def test_304_does_not_close_rows_that_were_in_the_last_fetch(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T0)
    for later in (T1, T2, T3):
        record_poll(session, raw_store, board.id, PollResponse(http_status=304), later)
    rows = source_rows(session)
    assert {r.closed_at for r in rows.values()} == {None}
    assert {r.last_seen_at for r in rows.values()} == {T3}
