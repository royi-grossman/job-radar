"""Job boards named by techmap company files."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from job_radar.companies.store import SOURCE_KEY, Stored
from job_radar.db.api import AtsBoard, BoardStatus, BoardTier

log = logging.getLogger(__name__)

_Key = tuple[str, str]


@dataclass(slots=True, frozen=True)
class BoardCounts:
    """What a board sync did."""

    created: int = 0
    off: int = 0
    conflicts: int = 0


def sync_boards(session: Session, stored: Sequence[Stored]) -> BoardCounts:
    """Create, keep or switch off the boards of the given companies. Never commits.

    A new board starts ``pending_review``. A board owned by another company is left where
    it is and counted as a conflict. Boards found by other means are never touched.
    """
    if not stored:
        return BoardCounts()
    company_ids = [item.company_id for item in stored]
    keys = [(str(ref.ats), ref.token) for item in stored for ref in item.company.boards]
    existing: dict[_Key, tuple[int, int, object]] = {}
    if keys:
        existing = {
            (row.ats, row.token): (row.id, row.company_id, row.extra)
            for row in session.execute(
                select(
                    AtsBoard.id, AtsBoard.company_id, AtsBoard.ats, AtsBoard.token, AtsBoard.extra
                ).where(tuple_(AtsBoard.ats, AtsBoard.token).in_(keys))
            )
        }
    new_rows: list[dict[str, object]] = []
    extra_updates: list[dict[str, object]] = []
    claimed: set[_Key] = set()
    conflicts = 0
    wanted: dict[int, set[_Key]] = {company_id: set() for company_id in company_ids}
    for item in stored:
        for ref in item.company.boards:
            key = (str(ref.ats), ref.token)
            wanted[item.company_id].add(key)
            known = existing.get(key)
            if known is None and key not in claimed:
                claimed.add(key)
                new_rows.append(
                    {
                        "company_id": item.company_id,
                        "ats": key[0],
                        "token": key[1],
                        "extra": dict(ref.extra),
                        "found_by": SOURCE_KEY,
                        "status": BoardStatus.PENDING_REVIEW.value,
                        "tier": BoardTier.NORMAL.value,
                    }
                )
            elif known is not None and known[1] == item.company_id:
                if known[2] != dict(ref.extra):
                    extra_updates.append({"id": known[0], "extra": dict(ref.extra)})
            else:
                conflicts += 1
                log.warning(
                    "board %s/%s of company %s already belongs to company id %s",
                    key[0],
                    key[1],
                    item.company.company_number,
                    known[1] if known else "(same batch)",
                )
    created = _insert_boards(session, new_rows)
    if extra_updates:
        session.execute(update(AtsBoard), extra_updates)
    return BoardCounts(created, _switch_off_missing(session, wanted), conflicts)


def _insert_boards(session: Session, rows: list[dict[str, object]]) -> int:
    if not rows:
        return 0
    stmt = (
        pg_insert(AtsBoard)
        .values(rows)
        .on_conflict_do_nothing(index_elements=[AtsBoard.ats, AtsBoard.token])
        .returning(AtsBoard.id)
    )
    return len(session.execute(stmt).all())


def _switch_off_missing(session: Session, wanted: dict[int, set[_Key]]) -> int:
    """Switch off boards techmap found for these companies that their file no longer lists."""
    rows = session.execute(
        select(AtsBoard.id, AtsBoard.company_id, AtsBoard.ats, AtsBoard.token).where(
            AtsBoard.company_id.in_(list(wanted)),
            AtsBoard.found_by == SOURCE_KEY,
            AtsBoard.status != BoardStatus.OFF.value,
        )
    )
    gone = [row.id for row in rows if (row.ats, row.token) not in wanted[row.company_id]]
    return _set_off(session, gone)


def switch_off_boards(session: Session, company_ids: Sequence[int]) -> int:
    """Switch off every board techmap found for the given (deleted) companies."""
    if not company_ids:
        return 0
    rows = session.execute(
        select(AtsBoard.id).where(
            AtsBoard.company_id.in_(list(company_ids)),
            AtsBoard.found_by == SOURCE_KEY,
            AtsBoard.status != BoardStatus.OFF.value,
        )
    )
    return _set_off(session, [row.id for row in rows])


def _set_off(session: Session, board_ids: list[int]) -> int:
    if board_ids:
        session.execute(
            update(AtsBoard)
            .where(AtsBoard.id.in_(board_ids))
            .values(status=BoardStatus.OFF.value)
            .execution_options(synchronize_session=False)
        )
    return len(board_ids)
