"""Companies: the searchable list and watching a company."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import Text, exists, func, literal, or_, select, tuple_

from job_radar.api import cursor as cursors
from job_radar.api.deps import SessionDep, UserDep
from job_radar.api.schemas import CompaniesPage, CompanyRow, WatchBody, WatchResult
from job_radar.db.api import AtsBoard, BoardStatus, Company, Posting, WatchedCompany
from job_radar.feeds.api import Ats
from job_radar.watchlist.api import watch_company

router = APIRouter(prefix="/api/v1")

APPROVED_STATUSES = (
    BoardStatus.OK.value,
    BoardStatus.STALE.value,
    BoardStatus.UNHEALTHY.value,
    BoardStatus.PAUSED.value,
)
_SORT_NAME = func.lower(Company.name)


def _like_pattern(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@router.get("/companies", response_model=CompaniesPage)
def list_companies(
    session: SessionDep,
    user_id: UserDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    watched: bool | None = None,
    has_boards: bool | None = None,
    ats: Annotated[list[Ats] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> CompaniesPage:
    """Companies by name (case-insensitive), with their approved boards and open postings."""
    after = None if cursor is None else cursors.decode(cursor, sort="name", order="asc")
    approved = AtsBoard.company_id == Company.id, AtsBoard.status.in_(APPROVED_STATUSES)
    boards = (
        select(func.count()).where(*approved).correlate(Company).scalar_subquery().label("boards")
    )
    postings = (
        select(func.count())
        .where(
            Posting.company_id == Company.id,
            Posting.closed_at.is_(None),
            Posting.in_israel.is_(True),
        )
        .correlate(Company)
        .scalar_subquery()
        .label("open_israel_postings")
    )
    watching = exists().where(
        WatchedCompany.user_id == user_id, WatchedCompany.company_id == Company.id
    )
    stmt = select(
        Company.id,
        Company.name,
        Company.name_he,
        Company.domain,
        _SORT_NAME.label("sort_name"),
        boards,
        postings,
        watching.label("watched"),
    )
    if q:
        pattern = _like_pattern(q)
        stmt = stmt.where(
            or_(
                Company.name.ilike(pattern, escape="\\"),
                Company.name_he.ilike(pattern, escape="\\"),
            )
        )
    if watched is not None:
        stmt = stmt.where(watching if watched else ~watching)
    if has_boards is not None:
        any_board = exists().where(*approved)
        stmt = stmt.where(any_board if has_boards else ~any_board)
    if ats:
        stmt = stmt.where(exists().where(*approved, AtsBoard.ats.in_([a.value for a in ats])))
    if after is not None:
        stmt = stmt.where(
            tuple_(_SORT_NAME, Company.id) > tuple_(literal(after.value, type_=Text), after.id)
        )
    found = session.execute(stmt.order_by(_SORT_NAME, Company.id).limit(limit + 1)).all()
    page = found[:limit]
    next_cursor = None
    if len(found) > limit:
        tail = page[-1]
        next_cursor = cursors.encode(cursors.Cursor("name", "asc", tail.sort_name, tail.id))
    return CompaniesPage(
        items=[
            CompanyRow(
                id=r.id,
                name=r.name,
                name_he=r.name_he,
                domain=r.domain,
                boards=r.boards,
                open_israel_postings=r.open_israel_postings,
                watched=r.watched,
            )
            for r in page
        ],
        next_cursor=next_cursor,
    )


@router.put("/companies/{id}/watch", response_model=WatchResult)
def put_company_watch(
    id: int,
    body: WatchBody,
    session: SessionDep,
    user_id: UserDep,
) -> WatchResult:
    try:
        watched = watch_company(session, user_id, id, body.watched)
    except LookupError:
        raise HTTPException(status_code=404, detail="company not found") from None
    return WatchResult(watched=watched)
