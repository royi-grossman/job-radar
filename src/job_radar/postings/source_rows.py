"""Source rows: parse a feed body and save it with one batched upsert."""

import logging
from collections.abc import Sequence
from dataclasses import asdict, dataclass, fields, replace
from datetime import datetime
from operator import attrgetter
from typing import Any, Final

from sqlalchemy import ARRAY, Row, Text, any_, func, literal, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from job_radar.db.api import AtsBoard, PostingSourceRow
from job_radar.feeds.api import PARSERS, Ats, Posting

log = logging.getLogger(__name__)

# The fields that make up a posting's content (the rest is bookkeeping).
CONTENT_FIELDS: Final = (
    "title",
    "location",
    "url",
    "apply_url",
    "body_text",
    "department",
    "published_at",
)
_CONTENT = attrgetter(*CONTENT_FIELDS)
# Keeps one statement far below the 65535 bind parameter limit.
_CHUNK_ROWS: Final = 1000


@dataclass(slots=True, frozen=True)
class UpsertResult:
    """Which external ids were inserted, and which existing ones changed or reopened."""

    new_ids: tuple[str, ...]
    changed_ids: tuple[str, ...]


def _without_nul(posting: Posting) -> Posting:
    """Postgres text (and jsonb strings) reject NUL, so drop it from every text field."""
    cleaned: dict[str, Any] = {
        field.name: value.replace("\x00", "")
        for field in fields(posting)
        if type(value := getattr(posting, field.name)) is str and "\x00" in value
    }
    return replace(posting, **cleaned) if cleaned else posting


def parse_postings(board: AtsBoard, body: bytes) -> list[Posting]:
    """Parse the whole body (``FeedParseError`` on a bad one), keeping the first of any id."""
    parsed = [_without_nul(p) for p in PARSERS[Ats(board.ats)].parse(board.token, body)]
    unique: dict[str, Posting] = {}
    for posting in parsed:
        if posting.external_id in unique:
            log.warning("duplicate external id %s on board %s", posting.external_id, board.id)
        else:
            unique[posting.external_id] = posting
    return list(unique.values())


def _payload(posting: Posting) -> dict[str, Any]:
    """The parsed posting as a JSON object (datetimes as ISO 8601 strings)."""
    data = asdict(posting)
    data["ats"] = posting.ats.value
    if posting.published_at is not None:
        data["published_at"] = posting.published_at.isoformat()
    return data


def load_existing(
    session: Session, source_key: str, external_ids: Sequence[str]
) -> dict[str, Row[Any]]:
    """The stored source rows for these ids, by external id (one query)."""
    if not external_ids:
        return {}
    ids = literal(list(external_ids), ARRAY(Text))
    stmt = select(
        PostingSourceRow.id,
        PostingSourceRow.external_id,
        PostingSourceRow.posting_id,
        PostingSourceRow.closed_at,
        PostingSourceRow.first_seen_at,
        *(getattr(PostingSourceRow, name) for name in CONTENT_FIELDS),
    ).where(PostingSourceRow.source_key == source_key, PostingSourceRow.external_id == any_(ids))
    return {row.external_id: row for row in session.execute(stmt)}


def classify(
    postings: Sequence[Posting], existing: dict[str, Row[Any]]
) -> tuple[list[str], list[str]]:
    """Split the fetched ids into new ones and existing ones that changed or reopened."""
    new_ids: list[str] = []
    changed_ids: list[str] = []
    for posting in postings:
        row = existing.get(posting.external_id)
        if row is None:
            new_ids.append(posting.external_id)
        elif row.closed_at is not None or _CONTENT(row) != _CONTENT(posting):
            changed_ids.append(posting.external_id)
    return new_ids, changed_ids


def upsert_source_rows(
    session: Session,
    board: AtsBoard,
    postings: Sequence[Posting],
    posting_ids: dict[str, int],
    now: datetime,
) -> None:
    """Insert or update every posting, in batches of one statement per thousand rows.

    ``posting_ids`` maps external ids to golden posting ids for rows that need a link
    (existing links are kept). ``first_seen_at`` is only ever set on insert (D-015).
    """
    for start in range(0, len(postings), _CHUNK_ROWS):
        values = [
            {
                "source_key": board.ats,
                "external_id": posting.external_id,
                "board_id": board.id,
                "posting_id": posting_ids.get(posting.external_id),
                "payload": _payload(posting),
                "first_seen_at": now,
                "last_seen_at": now,
                "missed_runs": 0,
                **{name: getattr(posting, name) for name in CONTENT_FIELDS},
            }
            for posting in postings[start : start + _CHUNK_ROWS]
        ]
        stmt = pg_insert(PostingSourceRow).values(values)
        excluded = stmt.excluded
        stmt = stmt.on_conflict_do_update(
            index_elements=["source_key", "external_id"],
            set_={
                **{name: excluded[name] for name in CONTENT_FIELDS},
                "payload": excluded.payload,
                "board_id": excluded.board_id,
                "posting_id": func.coalesce(PostingSourceRow.posting_id, excluded.posting_id),
                "last_seen_at": excluded.last_seen_at,
                "missed_runs": 0,
                "closed_at": None,
            },
        )
        session.execute(stmt)
