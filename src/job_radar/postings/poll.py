"""``record_poll``: save one board's poll response in the caller's transaction."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, RunStatus, SourceRun
from job_radar.feeds.api import FeedParseError
from job_radar.obs.api import span as trace_span
from job_radar.postings.closing import close_missing, load_open_rows, repeat_last_fetch
from job_radar.postings.events import announce_discovered, announce_run
from job_radar.postings.golden import (
    close_golden,
    create_golden,
    mark_seen,
    update_changed_golden,
)
from job_radar.postings.health import run_error, update_board_state, update_tier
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

log = logging.getLogger(__name__)

_OK_STATUS = 200


@dataclass(slots=True, frozen=True)
class _Applied:
    """What a poll did to the postings."""

    new: int = 0
    changed: int = 0
    closed: int = 0
    discovered: tuple[int, ...] = ()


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


def _store_raw(raw_store: RawStore, board: AtsBoard, body: bytes, now: datetime) -> str | None:
    """Keep the raw body so a parser bug can be fixed and replayed.

    The raw copy is a convenience: if the store fails, the poll goes on without it.
    """
    try:
        return raw_store.put(
            source_key=board.ats,
            name=f"board-{board.id}-{now.astimezone(UTC):%H%M%S%f}",
            body=body,
            fetched_at=now,
        )
    except Exception:
        log.warning("raw store failed for board %s", board.id, exc_info=True)
        return None


def _apply_fetch(session: Session, board: AtsBoard, body: bytes, now: datetime) -> _Applied:
    """Save a 200 body. Parsing comes first, so a bad body writes nothing."""
    with trace_span("parse"):
        postings = parse_postings(board, body)
    fetched_ids = {posting.external_id for posting in postings}
    open_rows = load_open_rows(session, board.id)
    existing = load_existing(session, board.ats, [posting.external_id for posting in postings])
    new_ids, changed_ids = classify(postings, existing)
    created = create_golden(session, board, postings, existing, now)
    links = {external_id: golden.posting_id for external_id, golden in created.items()}
    upsert_source_rows(session, board, postings, links, now)
    update_changed_golden(session, postings, existing, changed_ids, created, now)
    closing = close_missing(session, open_rows, fetched_ids, now)
    close_golden(session, closing.closed_posting_ids, now)
    mark_seen(session, board.id, now)
    discovered = announce_discovered(session, board, postings, created, set(new_ids))
    return _Applied(
        new=len(new_ids),
        changed=len(changed_ids),
        closed=closing.closed,
        discovered=discovered,
    )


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
    parse_error: str | None = None
    applied = _Applied()
    raw_key: str | None = None
    if status is RunStatus.OK and response.body is not None:
        raw_key = _store_raw(raw_store, board, response.body, now)  # before parsing
        try:
            applied = _apply_fetch(session, board, response.body, now)
        except FeedParseError as exc:
            status, parse_error = RunStatus.FAILED, str(exc)
    elif status is RunStatus.NOT_MODIFIED:
        closing = repeat_last_fetch(session, board.id, now)
        close_golden(session, closing.closed_posting_ids, now)
        mark_seen(session, board.id, now)
        applied = _Applied(closed=closing.closed)
    update_board_state(board, status, response, now)
    error = run_error(status, response, parse_error)
    run = SourceRun(
        source_key=board.ats,
        board_id=board.id,
        started_at=now,
        finished_at=now,
        status=status.value,
        http_status=response.http_status,
        requests=1,
        items_new=applied.new,
        items_changed=applied.changed,
        items_closed=applied.closed,
        raw_key=raw_key,
        error=error,
    )
    session.add(run)
    session.flush()
    update_tier(session, board, status, applied.new > 0, now)
    announce_run(session, board, run.id)
    return PollSummary(
        run_id=run.id,
        status=status,
        new=applied.new,
        changed=applied.changed,
        closed=applied.closed,
        raw_key=raw_key,
        discovered=applied.discovered,
    )
