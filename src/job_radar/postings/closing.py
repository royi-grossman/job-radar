"""Closing: a source row is closed after it is missing from enough polls in a row (D-016)."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import ARRAY, BigInteger, Row, any_, literal, select, update
from sqlalchemy.orm import Session

from job_radar.db.api import PostingSourceRow
from job_radar.feeds.api import reconcile


@dataclass(slots=True, frozen=True)
class ClosingResult:
    """How many rows this poll closed, and the golden postings that belong to them."""

    closed: int
    closed_posting_ids: tuple[int, ...]


def load_open_rows(session: Session, board_id: int) -> list[Row[Any]]:
    """The open source rows of one board (the partial index covers this query)."""
    stmt = select(
        PostingSourceRow.id,
        PostingSourceRow.external_id,
        PostingSourceRow.posting_id,
        PostingSourceRow.missed_runs,
    ).where(PostingSourceRow.board_id == board_id, PostingSourceRow.closed_at.is_(None))
    return list(session.execute(stmt))


def _ids(values: Sequence[int]) -> Any:
    return literal(list(values), ARRAY(BigInteger))


def close_missing(
    session: Session, open_rows: Sequence[Row[Any]], fetched_ids: set[str], now: datetime
) -> ClosingResult:
    """Count one more missed poll for the open rows that were not fetched, and close them.

    Rows that were fetched are not touched here (the upsert or the 304 step resets them).
    """
    result = reconcile({row.external_id: row.missed_runs for row in open_rows}, fetched_ids)
    groups: dict[tuple[int, bool], list[int]] = defaultdict(list)
    closed_posting_ids: list[int] = []
    for row in open_rows:
        if row.external_id in fetched_ids:
            continue
        closing = row.external_id in result.to_close
        groups[(result.misses[row.external_id], closing)].append(row.id)
        if closing and row.posting_id is not None:
            closed_posting_ids.append(row.posting_id)
    for (missed_runs, closing), row_ids in groups.items():
        values: dict[str, Any] = {"missed_runs": missed_runs}
        if closing:
            values["closed_at"] = now
        session.execute(
            update(PostingSourceRow)
            .where(PostingSourceRow.id == any_(_ids(row_ids)))
            .values(**values)
            .execution_options(synchronize_session=False)
        )
    return ClosingResult(closed=len(result.to_close), closed_posting_ids=tuple(closed_posting_ids))


def repeat_last_fetch(session: Session, board_id: int, now: datetime) -> ClosingResult:
    """A 304 means the feed is the same as at the last 200 (D-016).

    Open rows with ``missed_runs = 0`` were in that feed: they count as seen. Open rows
    with ``missed_runs >= 1`` were missing from it and still are: they go up by one.
    """
    open_rows = load_open_rows(session, board_id)
    seen = [row for row in open_rows if row.missed_runs == 0]
    if seen:
        session.execute(
            update(PostingSourceRow)
            .where(PostingSourceRow.id == any_(_ids([row.id for row in seen])))
            .values(last_seen_at=now)
            .execution_options(synchronize_session=False)
        )
    return close_missing(session, open_rows, {row.external_id for row in seen}, now)
