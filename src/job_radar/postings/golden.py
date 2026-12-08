"""Golden postings (D-018), one per source row until the cross-source merge task exists.

Nothing outside this module may assume the one-to-one link is permanent: the merge task
will relink source rows to shared golden postings.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import ARRAY, BigInteger, Row, any_, insert, literal, select, update
from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, Posting, PostingSourceRow
from job_radar.feeds.api import Posting as FeedPosting
from job_radar.feeds.api import is_in_israel
from job_radar.postings.source_rows import CONTENT_FIELDS


@dataclass(slots=True, frozen=True)
class NewGolden:
    """A golden posting created by this poll."""

    posting_id: int
    in_israel: bool


def create_golden(
    session: Session,
    board: AtsBoard,
    postings: Sequence[FeedPosting],
    existing: dict[str, Row[Any]],
    now: datetime,
) -> dict[str, NewGolden]:
    """Insert (in one statement) a golden posting for every fetched row that has none.

    That is every new row, plus any stored row whose ``posting_id`` is still empty.
    Returns the new golden postings by external id.
    """
    needing = [
        posting
        for posting in postings
        if (row := existing.get(posting.external_id)) is None or row.posting_id is None
    ]
    if not needing:
        return {}
    sources = dict.fromkeys(CONTENT_FIELDS, board.ats)
    values = []
    flags = []
    for posting in needing:
        row = existing.get(posting.external_id)
        flags.append(is_in_israel(posting.location))
        values.append(
            {
                "company_id": board.company_id,
                **{name: getattr(posting, name) for name in CONTENT_FIELDS},
                "in_israel": flags[-1],
                "first_seen_at": now if row is None else row.first_seen_at,
                "last_seen_at": now,
                "updated_at": now,
                "field_sources": sources,
            }
        )
    stmt = insert(Posting).returning(Posting.id, sort_by_parameter_order=True)
    ids = session.scalars(stmt, values).all()
    return {
        posting.external_id: NewGolden(posting_id=posting_id, in_israel=in_israel)
        for posting, posting_id, in_israel in zip(needing, ids, flags, strict=True)
    }


def update_changed_golden(
    session: Session,
    postings: Sequence[FeedPosting],
    existing: dict[str, Row[Any]],
    changed_ids: Sequence[str],
    created: dict[str, NewGolden],
    now: datetime,
) -> None:
    """Copy new content to the golden rows of changed or reopened source rows, and reopen them."""
    by_id = {posting.external_id: posting for posting in postings}
    values = []
    for external_id in changed_ids:
        row = existing[external_id]
        if row.posting_id is None or external_id in created:
            continue  # just created with the current content
        posting = by_id[external_id]
        values.append(
            {
                "id": row.posting_id,
                **{name: getattr(posting, name) for name in CONTENT_FIELDS},
                "in_israel": is_in_israel(posting.location),
                "updated_at": now,
                "closed_at": None,
            }
        )
    if values:
        session.execute(update(Posting), values)


def close_golden(session: Session, posting_ids: Sequence[int], now: datetime) -> None:
    """Close the golden postings of source rows that this poll closed."""
    if posting_ids:
        session.execute(
            update(Posting)
            .where(Posting.id == any_(literal(list(posting_ids), ARRAY(BigInteger))))
            .values(closed_at=now)
            .execution_options(synchronize_session=False)
        )


def mark_seen(session: Session, board_id: int, now: datetime) -> None:
    """Set ``last_seen_at`` on the golden postings of the board's rows that were just seen.

    After a poll, an open row with ``missed_runs = 0`` is exactly a row this poll saw
    (a 200 saw it; a 304 repeated the fetch that saw it).
    """
    seen = select(PostingSourceRow.posting_id).where(
        PostingSourceRow.board_id == board_id,
        PostingSourceRow.closed_at.is_(None),
        PostingSourceRow.missed_runs == 0,
        PostingSourceRow.posting_id.is_not(None),
    )
    session.execute(
        update(Posting)
        .where(Posting.id.in_(seen))
        .values(last_seen_at=now)
        .execution_options(synchronize_session=False)
    )
