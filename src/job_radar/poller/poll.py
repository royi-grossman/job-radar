"""Poll the pollable boards once and save what they return."""

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, BoardStatus, RunStatus
from job_radar.feeds.api import Ats
from job_radar.obs.api import poll_finished
from job_radar.obs.api import span as trace_span
from job_radar.poller.endpoints import HOSTS, fetch_board
from job_radar.poller.http import PoliteClient
from job_radar.postings.api import PollSummary, record_poll
from job_radar.rawstore.api import RawStore

log = logging.getLogger(__name__)

POLLABLE_STATUSES = frozenset(
    {BoardStatus.OK.value, BoardStatus.STALE.value, BoardStatus.UNHEALTHY.value}
)
DEFAULT_MIN_INTERVAL = timedelta(minutes=10)


@dataclass(slots=True, frozen=True)
class PollRunSummary:
    """What one run did.

    ``polled`` counts boards actually fetched. ``failed`` can be larger than ``polled - ok -
    not_modified - blocked`` because boards that could not be fetched (a Comeet board without
    its token) count as failed too.
    """

    polled: int = 0
    skipped_recent: int = 0
    ok: int = 0
    not_modified: int = 0
    failed: int = 0
    blocked: int = 0
    new: int = 0
    changed: int = 0
    closed: int = 0


@dataclass(slots=True)
class _Tally:
    polled: int = 0
    skipped_recent: int = 0
    ok: int = 0
    not_modified: int = 0
    failed: int = 0
    blocked: int = 0
    new: int = 0
    changed: int = 0
    closed: int = 0

    def add(self, summary: PollSummary) -> None:
        self.polled += 1
        self.new += summary.new
        self.changed += summary.changed
        self.closed += summary.closed
        match summary.status:
            case RunStatus.OK:
                self.ok += 1
            case RunStatus.NOT_MODIFIED:
                self.not_modified += 1
            case RunStatus.BLOCKED:
                self.blocked += 1
            case _:
                self.failed += 1

    def add_not_fetched(self) -> None:
        self.failed += 1

    def freeze(self) -> PollRunSummary:
        return PollRunSummary(
            polled=self.polled,
            skipped_recent=self.skipped_recent,
            ok=self.ok,
            not_modified=self.not_modified,
            failed=self.failed,
            blocked=self.blocked,
            new=self.new,
            changed=self.changed,
            closed=self.closed,
        )


class _Skipped(StrEnum):
    """Why a board was not fetched at all."""

    NOT_POLLABLE = "not pollable"  # status changed since the run was planned: not counted
    INCOMPLETE = "incomplete"  # cannot be fetched yet (missing board or token): counted failed


@dataclass(slots=True, frozen=True)
class _Candidate:
    board_id: int
    host: str
    ats: str


def _select_boards(
    session: Session,
    now: datetime,
    ats: Ats | None,
    board_ids: Sequence[int] | None,
    min_interval: timedelta,
    limit: int | None,
    tally: _Tally,
) -> list[_Candidate]:
    """The boards to poll: pollable, not polled lately, first ``limit`` by id.

    Grouped by host; the groups run in order of their lowest board id.
    """
    query = select(AtsBoard.id, AtsBoard.ats, AtsBoard.status, AtsBoard.last_polled_at)
    if ats is not None:
        query = query.where(AtsBoard.ats == ats.value)
    if board_ids is not None:
        query = query.where(AtsBoard.id.in_(board_ids))
    rows = session.execute(query.order_by(AtsBoard.id)).all()
    if board_ids is not None:
        for missing in sorted(set(board_ids) - {row.id for row in rows}):
            log.warning("board %s not found, skipped", missing)
    chosen: list[_Candidate] = []
    for row in rows:
        if row.status not in POLLABLE_STATUSES:
            if board_ids is not None:
                log.warning("board %s is %s, skipped", row.id, row.status)
            continue
        if row.last_polled_at is not None and now - row.last_polled_at < min_interval:
            tally.skipped_recent += 1
            continue
        chosen.append(_Candidate(row.id, HOSTS[Ats(row.ats)], row.ats))
    if limit is not None:
        chosen = chosen[:limit]
    first_id: dict[str, int] = {}
    for candidate in chosen:  # ascending ids, so the first one seen is the lowest
        first_id.setdefault(candidate.host, candidate.board_id)
    chosen.sort(key=lambda c: (first_id[c.host], c.board_id))
    return chosen


def _poll_one(
    session: Session,
    client: PoliteClient,
    raw_store: RawStore,
    now_fn: Callable[[], datetime],
    board_id: int,
) -> PollSummary | _Skipped:
    """Fetch and record one board, or say why it was not fetched."""
    board = session.get(AtsBoard, board_id)
    if board is None:
        log.warning("board %s disappeared, skipped", board_id)
        return _Skipped.INCOMPLETE
    if board.status not in POLLABLE_STATUSES:
        log.warning("board %s is now %s, skipped", board_id, board.status)
        return _Skipped.NOT_POLLABLE
    if board.ats == Ats.COMEET.value and not board.extra.get("api_token"):
        log.warning("board %s (comeet) has no api token: run check-boards first", board_id)
        return _Skipped.INCOMPLETE
    with trace_span("fetch"):
        result = fetch_board(client, board)
    with trace_span("save"):
        summary = record_poll(session, raw_store, board_id, result.to_poll_response(), now_fn())
        session.commit()
    return summary


def _outcome_name(outcome: PollSummary | _Skipped | None) -> str:
    """The poll outcome for the metrics: the run status, or why there was none."""
    if isinstance(outcome, PollSummary):
        return outcome.status.value
    return "not_fetched" if outcome is _Skipped.INCOMPLETE else "error"


def poll_boards(
    session_factory: Callable[[], Session],
    client: PoliteClient,
    raw_store: RawStore,
    now_fn: Callable[[], datetime],
    *,
    ats: Ats | None = None,
    board_ids: Sequence[int] | None = None,
    min_interval: timedelta = DEFAULT_MIN_INTERVAL,
    limit: int | None = None,
    on_result: Callable[[int, PollSummary | None], None] | None = None,
) -> PollRunSummary:
    """Poll every pollable board once, committing after each board.

    A board that fails (or throws) is counted and logged; the run goes on.
    ``on_result`` is called after each board with its id and its summary, or None when the
    board could not be polled at all.
    """
    tally = _Tally()
    with session_factory() as session:
        candidates = _select_boards(session, now_fn(), ats, board_ids, min_interval, limit, tally)
    for candidate in candidates:
        outcome: PollSummary | _Skipped | None
        started = time.perf_counter()
        with (
            trace_span("poll", board_id=candidate.board_id, hiring_system=candidate.ats) as span,
            session_factory() as session,
        ):
            try:
                outcome = _poll_one(session, client, raw_store, now_fn, candidate.board_id)
            except Exception:
                session.rollback()
                log.exception("poll of board %s failed", candidate.board_id)
                outcome = None
            span.set("outcome", _outcome_name(outcome))
        if outcome is _Skipped.NOT_POLLABLE:
            continue
        found = outcome if isinstance(outcome, PollSummary) else None
        poll_finished(
            candidate.ats,
            _outcome_name(outcome),
            time.perf_counter() - started,
            new=found.new if found else 0,
            changed=found.changed if found else 0,
            closed=found.closed if found else 0,
        )
        summary = outcome if isinstance(outcome, PollSummary) else None
        if summary is not None:
            tally.add(summary)
        elif outcome is _Skipped.INCOMPLETE:
            tally.add_not_fetched()
        else:  # it threw while fetching or saving
            tally.polled += 1
            tally.failed += 1
        if on_result is not None:
            on_result(candidate.board_id, summary)
    return tally.freeze()
