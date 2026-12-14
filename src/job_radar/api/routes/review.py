"""Review: boards waiting for a decision."""

from typing import Annotated, Final
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import case, func, select

from job_radar.api.board_sql import latest_errors
from job_radar.api.deps import LogosDep, SessionDep
from job_radar.api.schemas import BoardDecision, BoardDecisionBody, ReviewBoard, ReviewBoards
from job_radar.companies.api import BoardNeedsToken, BoardNotPending, set_board_status
from job_radar.db.api import AtsBoard, BoardStatus, Company
from job_radar.feeds.api import Ats

router = APIRouter(prefix="/api/v1")

_DECISIONS: Final = {"approve": BoardStatus.OK, "reject": BoardStatus.OFF}
_PENDING = AtsBoard.status == BoardStatus.PENDING_REVIEW.value


def board_url(ats: str, token: str) -> str | None:
    """A public page of the board (what a person would open to see its jobs)."""
    match ats:
        case Ats.GREENHOUSE.value:
            return f"https://boards.greenhouse.io/{quote(token, safe='')}"
        case Ats.LEVER.value:
            return f"https://jobs.lever.co/{quote(token, safe='')}"
        case Ats.COMEET.value:
            slug, _, uid = token.partition("/")
            if not slug or not uid or "/" in uid:
                return None
            return f"https://www.comeet.com/jobs/{quote(slug, safe='')}/{quote(uid, safe='')}"
    return None


@router.get("/review/boards", response_model=ReviewBoards)
def list_review_boards(
    session: SessionDep, logos: LogosDep, limit: Annotated[int, Query(ge=1, le=200)] = 100
) -> ReviewBoards:
    """Boards in ``pending_review``, those with a name-match score first, lowest id first."""
    rows = session.execute(
        select(
            AtsBoard.id,
            AtsBoard.company_id,
            Company.name.label("company_name"),
            Company.domain.label("company_domain"),
            Company.company_number,
            AtsBoard.ats,
            AtsBoard.token,
            AtsBoard.match_score,
            AtsBoard.found_by,
        )
        .join(Company, Company.id == AtsBoard.company_id)
        .where(_PENDING)
        .order_by(case((AtsBoard.match_score.is_(None), 1), else_=0), AtsBoard.id)
        .limit(limit)
    ).all()
    total = session.scalar(select(func.count()).select_from(AtsBoard).where(_PENDING)) or 0
    errors = latest_errors(session, (r.id for r in rows))
    return ReviewBoards(
        items=[
            ReviewBoard(
                id=r.id,
                company_id=r.company_id,
                company_name=r.company_name,
                company_domain=r.company_domain,
                has_logo=logos.has(r.company_number),
                ats=r.ats,
                token=r.token,
                board_url=board_url(r.ats, r.token),
                match_score=r.match_score,
                found_by=r.found_by,
                last_error=errors.get(r.id),
            )
            for r in rows
        ],
        total=total,
    )


@router.put(
    "/review/boards/{id}",
    response_model=BoardDecision,
    responses={
        404: {"description": "No such board"},
        409: {"description": "The board is not waiting for review, or needs its token first"},
    },
)
def decide_review_board(id: int, body: BoardDecisionBody, session: SessionDep) -> BoardDecision:
    """Approve (the board is polled from now on) or reject (the board is switched off)."""
    status = _DECISIONS[body.decision]
    try:
        set_board_status(session, id, status, only_pending=True, require_token=True)
    except LookupError:
        raise HTTPException(status_code=404, detail="board not found") from None
    except BoardNotPending as exc:
        raise HTTPException(
            status_code=409, detail=f"board is {exc.status}, not pending review"
        ) from None
    except BoardNeedsToken:
        raise HTTPException(
            status_code=409, detail="this board has no API token yet; it cannot be approved"
        ) from None
    return BoardDecision(id=id, status=status.value)
