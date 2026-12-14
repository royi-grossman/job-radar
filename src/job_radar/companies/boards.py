"""Job boards named by techmap company files."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from job_radar.companies.store import SOURCE_KEY, Stored
from job_radar.db.api import AtsBoard, BoardStatus, BoardTier
from job_radar.feeds.api import Ats

log = logging.getLogger(__name__)

_Key = tuple[str, str]


class BoardNotPending(Exception):
    """The board is no longer waiting for review; ``status`` is what it is now."""

    def __init__(self, board_id: int, status: str) -> None:
        super().__init__(f"board {board_id} is {status}, not pending review")
        self.status = status


class BoardNeedsToken(Exception):
    """A Comeet board cannot be approved before its API token has been found."""


@dataclass(slots=True, frozen=True)
class BoardCounts:
    """What a board sync did."""

    created: int = 0
    off: int = 0
    conflicts: int = 0
    changed_companies: frozenset[int] = frozenset()


def sync_boards(session: Session, stored: Sequence[Stored]) -> BoardCounts:
    """Create, keep or switch off the boards of the given companies. Never commits.

    A new board starts ``pending_review``; a switched-off board that its company lists again
    goes back to ``pending_review``. A board owned by another company is left where it is and
    counted as a conflict. Boards found by other means are never touched. The result names
    the companies whose set of boards changed.
    """
    if not stored:
        return BoardCounts()
    company_ids = [item.company_id for item in stored]
    keys = [(str(ref.ats), ref.token) for item in stored for ref in item.company.boards]
    existing: dict[_Key, tuple[int, int, dict[str, object] | None, str, str]] = {}
    if keys:
        existing = {
            (row.ats, row.token): (row.id, row.company_id, row.extra, row.status, row.found_by)
            for row in session.execute(
                select(
                    AtsBoard.id,
                    AtsBoard.company_id,
                    AtsBoard.ats,
                    AtsBoard.token,
                    AtsBoard.extra,
                    AtsBoard.status,
                    AtsBoard.found_by,
                ).where(tuple_(AtsBoard.ats, AtsBoard.token).in_(keys))
            )
        }
    new_rows: list[dict[str, object]] = []
    extra_updates: list[dict[str, object]] = []
    revived: list[int] = []
    changed: set[int] = set()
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
                if known[4] != SOURCE_KEY:
                    continue  # found by other means: never touched
                if known[3] == BoardStatus.OFF.value:
                    revived.append(known[0])
                    changed.add(item.company_id)
                # Merge, so keys added later (e.g. an API token) survive a re-sync.
                merged: dict[str, object] = {**(known[2] or {}), **ref.extra}
                if known[2] != merged:
                    extra_updates.append({"id": known[0], "extra": merged})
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
    changed.update(created)
    if extra_updates:
        session.execute(update(AtsBoard), extra_updates)
    if revived:
        session.execute(
            update(AtsBoard)
            .where(AtsBoard.id.in_(revived))
            .values(status=BoardStatus.PENDING_REVIEW.value)
            .execution_options(synchronize_session=False)
        )
    off = _switch_off_missing(session, wanted)
    changed.update(off)
    return BoardCounts(len(created), sum(map(len, off.values())), conflicts, frozenset(changed))


def _insert_boards(session: Session, rows: list[dict[str, object]]) -> list[int]:
    """Insert new boards; returns the company id of each board actually created."""
    if not rows:
        return []
    stmt = (
        pg_insert(AtsBoard)
        .values(rows)
        .on_conflict_do_nothing(index_elements=[AtsBoard.ats, AtsBoard.token])
        .returning(AtsBoard.company_id)
    )
    return [row.company_id for row in session.execute(stmt)]


def _switch_off_missing(session: Session, wanted: dict[int, set[_Key]]) -> dict[int, list[int]]:
    """Switch off boards techmap found that their company's file no longer lists.

    Returns the switched-off board ids by company id.
    """
    rows = session.execute(
        select(AtsBoard.id, AtsBoard.company_id, AtsBoard.ats, AtsBoard.token).where(
            AtsBoard.company_id.in_(list(wanted)),
            AtsBoard.found_by == SOURCE_KEY,
            AtsBoard.status != BoardStatus.OFF.value,
        )
    )
    gone: dict[int, list[int]] = {}
    for row in rows:
        if (row.ats, row.token) not in wanted[row.company_id]:
            gone.setdefault(row.company_id, []).append(row.id)
    _set_off(session, [board_id for ids in gone.values() for board_id in ids])
    return gone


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


def set_board_status(
    session: Session,
    board_id: int,
    status: BoardStatus,
    *,
    only_pending: bool = False,
    require_token: bool = False,
) -> str:
    """Set the status of one board and return the status it had. Never commits.

    The row is locked until the caller's transaction ends, so two decisions on the same board
    cannot both win. Raises ``LookupError`` for an unknown board. With ``only_pending`` a board
    in any other state raises ``BoardNotPending``; with ``require_token`` approving a Comeet
    board that has no API token raises ``BoardNeedsToken``.
    """
    board = session.scalars(
        select(AtsBoard).where(AtsBoard.id == board_id).with_for_update()
    ).one_or_none()
    if board is None:
        raise LookupError(f"unknown board id {board_id}")
    before = board.status
    if only_pending and before != BoardStatus.PENDING_REVIEW.value:
        raise BoardNotPending(board_id, before)
    if (
        require_token
        and status is BoardStatus.OK
        and board.ats == Ats.COMEET.value
        and not board.extra.get("api_token")
    ):
        raise BoardNeedsToken(f"board {board_id} has no API token yet")
    board.status = status.value
    return before
