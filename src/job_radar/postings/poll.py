"""``record_poll``: save one board's poll response in the caller's transaction."""

from datetime import datetime

from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, RunStatus, SourceRun
from job_radar.postings.models import (
    BLOCKED_STATUSES,
    NOT_MODIFIED_STATUS,
    PollResponse,
    PollSummary,
)
from job_radar.rawstore.api import RawStore

_OK_STATUS = 200


def _status_for(response: PollResponse) -> RunStatus:
    """The run status by HTTP outcome (parse failures are decided later)."""
    http_status = response.http_status
    if http_status == _OK_STATUS and response.body is not None:
        return RunStatus.OK
    if http_status == NOT_MODIFIED_STATUS:
        return RunStatus.NOT_MODIFIED
    if http_status in BLOCKED_STATUSES:
        return RunStatus.BLOCKED
    return RunStatus.FAILED


def record_poll(
    session: Session,
    raw_store: RawStore,
    board_id: int,
    response: PollResponse,
    now: datetime,
) -> PollSummary:
    """Save one poll of one board and write its run log row.

    Never commits or rolls back: the caller owns the transaction. Flushes, so ids exist.
    Raises ``ValueError`` for a naive ``now`` and ``LookupError`` for an unknown board;
    nothing is written then.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    board = session.get(AtsBoard, board_id, with_for_update=True)
    if board is None:
        raise LookupError(f"unknown board id {board_id}")
    status = _status_for(response)
    run = SourceRun(
        source_key=board.ats,
        board_id=board.id,
        started_at=now,
        finished_at=now,
        status=status.value,
        http_status=response.http_status,
        requests=1,
        items_new=0,
        items_changed=0,
        items_closed=0,
        raw_key=None,
        error=None,
    )
    session.add(run)
    session.flush()
    return PollSummary(
        run_id=run.id,
        status=status,
        new=0,
        changed=0,
        closed=0,
        raw_key=None,
        discovered=(),
    )
