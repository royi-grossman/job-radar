"""The run log row and the caller-error rules of record_poll."""

from datetime import datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from job_radar.db.api import RunStatus, SourceRun
from job_radar.postings.api import PollResponse, record_poll
from job_radar.rawstore.api import LocalRawStore
from tests.postings.unit.helpers import T0, job, make_board, ok


def _runs(session: Session) -> list[SourceRun]:
    return list(session.scalars(select(SourceRun).order_by(SourceRun.id)))


def test_one_run_row_with_the_call_time_and_http_status(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    summary = record_poll(session, raw_store, board.id, ok(job(1)), T0)
    (run,) = _runs(session)
    assert summary.run_id == run.id
    assert (run.source_key, run.board_id, run.http_status, run.requests) == (
        "greenhouse",
        board.id,
        200,
        1,
    )
    assert (run.started_at, run.finished_at) == (T0, T0)


@pytest.mark.parametrize(
    ("response", "status"),
    [
        (PollResponse(http_status=304), RunStatus.NOT_MODIFIED),
        (PollResponse(http_status=403), RunStatus.BLOCKED),
        (PollResponse(http_status=429), RunStatus.BLOCKED),
        (PollResponse(http_status=500), RunStatus.FAILED),
        (PollResponse(http_status=None, error="timeout"), RunStatus.FAILED),
        (PollResponse(http_status=200, body=None), RunStatus.FAILED),
    ],
)
def test_run_status_follows_the_http_outcome(
    session: Session, raw_store: LocalRawStore, response: PollResponse, status: RunStatus
) -> None:
    board = make_board(session)
    summary = record_poll(session, raw_store, board.id, response, T0)
    assert summary.status == status
    assert _runs(session)[0].status == status.value
    assert _runs(session)[0].http_status == response.http_status


def test_unknown_board_raises_lookup_error_and_writes_nothing(
    session: Session, raw_store: LocalRawStore
) -> None:
    with pytest.raises(LookupError):
        record_poll(session, raw_store, 999, ok(job(1)), T0)
    assert session.scalar(select(func.count()).select_from(SourceRun)) == 0


def test_naive_now_raises_value_error_and_writes_nothing(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    with pytest.raises(ValueError, match="timezone-aware"):
        record_poll(session, raw_store, board.id, ok(job(1)), datetime(2026, 12, 1, 10, 0))
    assert session.scalar(select(func.count()).select_from(SourceRun)) == 0
