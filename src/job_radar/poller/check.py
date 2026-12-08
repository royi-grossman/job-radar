"""Board name check: does the name a hiring system shows fit the company we linked it to?"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from job_radar.db.api import Ats, AtsBoard, BoardStatus, Company
from job_radar.poller.endpoints import lookup_board_name
from job_radar.poller.http import PoliteClient
from job_radar.resolve.api import MatchOutcome, MatchThresholds, best_match

log = logging.getLogger(__name__)

_DEFAULT_THRESHOLDS = MatchThresholds()


class CheckOutcome(StrEnum):
    """What a board check decided."""

    APPROVED = "approved"
    REVIEW = "review"
    REJECTED = "rejected"
    FAILED = "failed"


@dataclass(slots=True, frozen=True)
class BoardCheck:
    """The result of checking one board."""

    board_id: int
    outcome: CheckOutcome
    score: float | None
    board_name: str | None
    reason: str


def _failed(board_id: int, reason: str, board_name: str | None = None) -> BoardCheck:
    return BoardCheck(board_id, CheckOutcome.FAILED, None, board_name, reason)


def domain_stem(domain: str | None) -> str | None:
    """The first label of a domain: ``acme`` for ``www.acme.co.il``."""
    if not domain:
        return None
    host = domain.strip().lower().removeprefix("www.")
    return host.split(".")[0] or None


def _company_names(company: Company) -> list[str]:
    names = (company.name, company.name_he, company.legal_name_he, domain_stem(company.domain))
    return [name for name in names if name]


_OUTCOMES = {
    MatchOutcome.ACCEPT: (CheckOutcome.APPROVED, BoardStatus.OK),
    MatchOutcome.REVIEW: (CheckOutcome.REVIEW, BoardStatus.PENDING_REVIEW),
    MatchOutcome.REJECT: (CheckOutcome.REJECTED, BoardStatus.OFF),
}


def check_board(
    session: Session,
    client: PoliteClient,
    board_id: int,
    t: MatchThresholds = _DEFAULT_THRESHOLDS,
) -> BoardCheck:
    """Check one board waiting for review and commit the decision.

    Raises ``LookupError`` for an unknown board. A board that is not waiting for
    review is left alone. When the lookup fails the board is left unchanged (it is
    tried again on the next run), except that a refusal (403 or 429) pauses it.
    """
    board = session.get(AtsBoard, board_id)
    if board is None:
        raise LookupError(f"unknown board id {board_id}")
    if board.status != BoardStatus.PENDING_REVIEW.value:
        session.rollback()
        return _failed(board_id, f"board is {board.status}, not pending review")
    company = session.get(Company, board.company_id)
    if company is None:  # the foreign key rules this out
        session.rollback()
        return _failed(board_id, "board has no company")
    found = lookup_board_name(client, board)
    if found.name is None:
        reason = found.failure or "no board name"
        if found.blocked:
            board.status = BoardStatus.PAUSED.value
            reason += " (board paused)"
        session.commit()
        log.warning("board %s (%s) check failed: %s", board_id, board.ats, reason)
        return _failed(board_id, reason)
    match = best_match(found.name, _company_names(company), t)
    outcome, status = _OUTCOMES[match.outcome]
    if found.extra:
        board.extra = {**board.extra, **found.extra}
    board.match_score = match.score
    board.status = status.value
    session.commit()
    log.info("board %s (%s) check: %s, score %.0f", board_id, board.ats, outcome, match.score)
    return BoardCheck(board_id, outcome, match.score, found.name, f"name match {match.score:.0f}")


def check_pending_boards(
    session_factory: Callable[[], Session],
    client: PoliteClient,
    *,
    limit: int | None = None,
    ats: Ats | None = None,
    t: MatchThresholds = _DEFAULT_THRESHOLDS,
) -> list[BoardCheck]:
    """Check boards waiting for review, lowest id first, one commit per board.

    ``ats`` limits the run to one hiring system.

    A board that already has a match score was sent to the owner earlier, so it is skipped.
    """
    with session_factory() as session:
        query = (
            select(AtsBoard.id)
            .where(
                AtsBoard.status == BoardStatus.PENDING_REVIEW.value,
                AtsBoard.match_score.is_(None),
            )
            .order_by(AtsBoard.id)
        )
        if ats is not None:
            query = query.where(AtsBoard.ats == ats.value)
        if limit is not None:
            query = query.limit(limit)
        board_ids = list(session.scalars(query))
    results: list[BoardCheck] = []
    for board_id in board_ids:
        with session_factory() as session:
            try:
                results.append(check_board(session, client, board_id, t))
            except Exception:
                session.rollback()
                log.exception("check of board %s failed", board_id)
                results.append(_failed(board_id, "unexpected error"))
    return results
