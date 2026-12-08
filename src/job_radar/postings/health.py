"""Board state after a poll: last poll time, ETag, failure counter and status."""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, BoardStatus, BoardTier, RunStatus, SourceRun
from job_radar.postings.models import STALE_AFTER, UNHEALTHY_AFTER_FAILURES, PollResponse

# Statuses that a failure streak must not overwrite: someone decided them on purpose.
_KEEP_ON_FAILURE = frozenset({BoardStatus.PAUSED.value, BoardStatus.OFF.value})


def run_error(status: RunStatus, response: PollResponse, parse_error: str | None) -> str | None:
    """The text for ``source_run.error``: the caller's text, the parse error, or the status."""
    if status not in (RunStatus.FAILED, RunStatus.BLOCKED):
        return None
    if response.error:
        return response.error.replace("\x00", "")
    if parse_error:
        return parse_error.replace("\x00", "")
    if response.http_status is None:
        return "no response"
    return f"HTTP {response.http_status}"


def update_board_state(
    board: AtsBoard, status: RunStatus, response: PollResponse, now: datetime
) -> None:
    """Apply the outcome of one poll to the board row (the caller flushes)."""
    board.last_polled_at = now
    if status in (RunStatus.OK, RunStatus.NOT_MODIFIED):
        board.consecutive_failures = 0
        if board.status == BoardStatus.UNHEALTHY.value:
            board.status = BoardStatus.OK.value
        if status is RunStatus.OK:
            board.etag = response.etag
    elif status is RunStatus.BLOCKED:
        board.status = BoardStatus.PAUSED.value
    elif status is RunStatus.FAILED:
        board.consecutive_failures += 1
        if (
            board.consecutive_failures >= UNHEALTHY_AFTER_FAILURES
            and board.status not in _KEEP_ON_FAILURE
        ):
            board.status = BoardStatus.UNHEALTHY.value


def update_tier(
    session: Session, board: AtsBoard, status: RunStatus, inserted: bool, now: datetime
) -> None:
    """Move the board between the normal and stale tiers (D-016).

    Call after the run row is flushed: for a board that never had a posting, the age
    comes from its earliest ``ok`` run. Fast-tier promotion is not done here.
    """
    if inserted:
        board.newest_posting_at = now
        if board.tier == BoardTier.STALE.value:
            board.tier = BoardTier.NORMAL.value
        return
    if status not in (RunStatus.OK, RunStatus.NOT_MODIFIED):
        return
    newest = board.newest_posting_at
    if newest is None:
        newest = session.scalar(
            select(func.min(SourceRun.started_at)).where(
                SourceRun.board_id == board.id, SourceRun.status == RunStatus.OK.value
            )
        )
    if newest is not None and newest < now - STALE_AFTER:
        board.tier = BoardTier.STALE.value
