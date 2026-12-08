"""Blocked and failed polls, the failure counter and the board status."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, BoardStatus, SourceRun
from job_radar.postings.api import PollResponse, record_poll
from job_radar.rawstore.api import LocalRawStore
from tests.postings.unit.helpers import T0, job, make_board, ok, source_rows

BAD_BODY = PollResponse(http_status=200, body=b"not json")


def _board(session: Session, board_id: int) -> AtsBoard:
    session.expire_all()
    board = session.get(AtsBoard, board_id)
    assert board is not None
    return board


def _error(session: Session, run_id: int) -> str | None:
    run = session.get(SourceRun, run_id)
    assert run is not None
    return run.error


@pytest.mark.parametrize("http_status", [403, 429])
def test_blocked_pauses_the_board_and_leaves_postings_alone(
    session: Session, raw_store: LocalRawStore, http_status: int
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T0)
    before = {
        k: (r.missed_runs, r.last_seen_at, r.closed_at) for k, r in source_rows(session).items()
    }
    later = T0.replace(hour=11)
    summary = record_poll(session, raw_store, board.id, PollResponse(http_status), later)
    assert (summary.status.value, summary.new, summary.changed, summary.closed) == (
        "blocked",
        0,
        0,
        0,
    )
    assert _board(session, board.id).status == BoardStatus.PAUSED.value
    assert _board(session, board.id).last_polled_at == later
    assert _error(session, summary.run_id) == f"HTTP {http_status}"
    after = {
        k: (r.missed_runs, r.last_seen_at, r.closed_at) for k, r in source_rows(session).items()
    }
    assert after == before


@pytest.mark.parametrize(
    "response",
    [
        PollResponse(http_status=500),
        PollResponse(http_status=None, error="timeout"),
        BAD_BODY,
    ],
)
def test_failure_counts_and_never_touches_postings(
    session: Session, raw_store: LocalRawStore, response: PollResponse
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1)), T0)
    record_poll(session, raw_store, board.id, ok(), T0.replace(hour=11))  # row 1 missed once
    summary = record_poll(session, raw_store, board.id, response, T0.replace(hour=12))
    assert summary.status.value == "failed"
    assert _board(session, board.id).consecutive_failures == 1
    row = source_rows(session)["1"]
    assert (row.missed_runs, row.closed_at) == (1, None)


def test_failure_error_text(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    texts = [
        _error(session, record_poll(session, raw_store, board.id, response, T0).run_id)
        for response in (
            PollResponse(http_status=500),
            PollResponse(http_status=None),
            PollResponse(http_status=None, error="timeout"),
            PollResponse(http_status=502, error="bad gateway from proxy"),
            BAD_BODY,
        )
    ]
    assert texts == [
        "HTTP 500",
        "no response",
        "timeout",
        "bad gateway from proxy",
        "payload is not valid JSON",
    ]


def test_second_failure_makes_the_board_unhealthy_and_a_good_poll_recovers(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    board.status = BoardStatus.OK.value
    session.commit()
    record_poll(session, raw_store, board.id, PollResponse(http_status=500), T0)
    assert _board(session, board.id).status == BoardStatus.OK.value
    record_poll(session, raw_store, board.id, PollResponse(http_status=500), T0)
    assert _board(session, board.id).status == BoardStatus.UNHEALTHY.value
    record_poll(session, raw_store, board.id, ok(job(1)), T0)
    recovered = _board(session, board.id)
    assert (recovered.status, recovered.consecutive_failures) == (BoardStatus.OK.value, 0)


def test_paused_board_stays_paused_through_further_failures(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, PollResponse(http_status=500), T0)
    record_poll(session, raw_store, board.id, PollResponse(http_status=403), T0)
    paused = _board(session, board.id)
    assert (paused.status, paused.consecutive_failures) == (BoardStatus.PAUSED.value, 1)
    record_poll(session, raw_store, board.id, PollResponse(http_status=500), T0)
    assert _board(session, board.id).status == BoardStatus.PAUSED.value


@pytest.mark.parametrize(
    "status",
    [BoardStatus.PENDING_REVIEW, BoardStatus.STALE, BoardStatus.PAUSED, BoardStatus.OFF],
)
def test_a_failure_streak_only_changes_an_ok_board(
    session: Session, raw_store: LocalRawStore, status: BoardStatus
) -> None:
    board = make_board(session)
    board.status = status.value
    session.commit()
    for _ in range(3):
        record_poll(session, raw_store, board.id, PollResponse(http_status=500), T0)
    kept = _board(session, board.id)
    assert (kept.status, kept.consecutive_failures) == (status.value, 3)


@pytest.mark.parametrize(
    "status", [BoardStatus.PENDING_REVIEW, BoardStatus.STALE, BoardStatus.OK, BoardStatus.UNHEALTHY]
)
def test_blocked_pauses_any_board_that_is_not_off(
    session: Session, raw_store: LocalRawStore, status: BoardStatus
) -> None:
    board = make_board(session)
    board.status = status.value
    session.commit()
    record_poll(session, raw_store, board.id, PollResponse(http_status=429), T0)
    assert _board(session, board.id).status == BoardStatus.PAUSED.value


def test_blocked_leaves_an_off_board_off(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    board.status = BoardStatus.OFF.value
    session.commit()
    summary = record_poll(session, raw_store, board.id, PollResponse(http_status=403), T0)
    assert summary.status.value == "blocked"
    assert _board(session, board.id).status == BoardStatus.OFF.value


@pytest.mark.parametrize("status", [BoardStatus.PENDING_REVIEW, BoardStatus.STALE, BoardStatus.OFF])
def test_success_sets_ok_only_from_unhealthy(
    session: Session, raw_store: LocalRawStore, status: BoardStatus
) -> None:
    board = make_board(session)
    board.status = status.value
    session.commit()
    record_poll(session, raw_store, board.id, ok(job(1)), T0)
    record_poll(session, raw_store, board.id, PollResponse(http_status=304), T0)
    assert _board(session, board.id).status == status.value


def test_paused_board_stays_paused_after_an_ok_poll(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    board.status = BoardStatus.PAUSED.value
    session.commit()
    record_poll(session, raw_store, board.id, ok(job(1)), T0)
    assert _board(session, board.id).status == BoardStatus.PAUSED.value


def test_etag_is_saved_cleared_and_kept(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), etag='"v1"'), T0)
    assert _board(session, board.id).etag == '"v1"'
    record_poll(session, raw_store, board.id, PollResponse(http_status=304), T0)
    record_poll(session, raw_store, board.id, PollResponse(http_status=500), T0)
    assert _board(session, board.id).etag == '"v1"'
    record_poll(session, raw_store, board.id, ok(job(1)), T0)
    assert _board(session, board.id).etag is None


def test_ok_and_304_set_last_polled_at(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    later = T0.replace(hour=11)
    record_poll(session, raw_store, board.id, ok(job(1)), T0)
    assert _board(session, board.id).last_polled_at == T0
    record_poll(session, raw_store, board.id, PollResponse(http_status=304), later)
    assert _board(session, board.id).last_polled_at == later
    assert len(list(session.scalars(select(SourceRun)))) == 2
