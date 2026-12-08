"""``record_poll``: save one board's poll response in the caller's transaction."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, RunStatus, SourceRun
from job_radar.feeds.api import FeedParseError
from job_radar.postings.models import (
    BLOCKED_STATUSES,
    NOT_MODIFIED_STATUS,
    PollResponse,
    PollSummary,
)
from job_radar.postings.source_rows import (
    classify,
    load_existing,
    parse_postings,
    upsert_source_rows,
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


@dataclass(slots=True, frozen=True)
class _Fetched:
    new: int
    changed: int


def _apply_fetch(session: Session, board: AtsBoard, body: bytes, now: datetime) -> _Fetched:
    """Save a 200 body. Parsing comes first, so a bad body writes nothing."""
    postings = parse_postings(board, body)
    existing = load_existing(session, board.ats, [p.external_id for p in postings])
    new_ids, changed_ids = classify(postings, existing)
    upsert_source_rows(session, board, postings, {}, now)
    return _Fetched(new=len(new_ids), changed=len(changed_ids))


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
    error: str | None = None
    fetched = _Fetched(new=0, changed=0)
    if status is RunStatus.OK and response.body is not None:
        try:
            fetched = _apply_fetch(session, board, response.body, now)
        except FeedParseError as exc:
            status, error = RunStatus.FAILED, str(exc)
    run = SourceRun(
        source_key=board.ats,
        board_id=board.id,
        started_at=now,
        finished_at=now,
        status=status.value,
        http_status=response.http_status,
        requests=1,
        items_new=fetched.new,
        items_changed=fetched.changed,
        items_closed=0,
        raw_key=None,
        error=error,
    )
    session.add(run)
    session.flush()
    return PollSummary(
        run_id=run.id,
        status=status,
        new=fetched.new,
        changed=fetched.changed,
        closed=0,
        raw_key=None,
        discovered=(),
    )
