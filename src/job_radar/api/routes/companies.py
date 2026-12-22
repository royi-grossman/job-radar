"""Companies: the searchable list, the summary, one company's page, its logo and watching."""

from datetime import timedelta
from typing import Annotated, Final

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response
from sqlalchemy import Select, Text, and_, exists, func, literal, or_, select, tuple_
from sqlalchemy.orm import InstrumentedAttribute

from job_radar.api import cursor as cursors
from job_radar.api.board_sql import latest_errors
from job_radar.api.deps import ClockDep, LogosDep, SessionDep, UserDep
from job_radar.api.schemas import (
    CompaniesPage,
    CompaniesSummary,
    CompanyBoardOut,
    CompanyChangeOut,
    CompanyCoverage,
    CompanyDetail,
    CompanyRow,
    CompanySort,
    ValueCount,
    WatchBody,
    WatchResult,
)
from job_radar.db.api import (
    AtsBoard,
    BoardStatus,
    Company,
    CompanyChange,
    Posting,
    WatchedCompany,
)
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
_CHANGES_SHOWN: Final = 50
_LOGO_TYPES: Final = {
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
}
_LOGO_HEADERS: Final = {
    "Cache-Control": "public, max-age=86400",
    "X-Content-Type-Options": "nosniff",
    # An SVG opened on its own page must not run anything.
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
}


def _like_pattern(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _roles_position(value: str) -> tuple[int, str]:
    """The posting count and the name in the cursor of a list sorted by open postings."""
    count, separator, name = value.partition(":")
    if not separator or not count.isascii() or not count.isdigit() or len(count) > 9:
        raise cursors.CursorError("bad cursor")
    return int(count), name


@router.get("/companies", response_model=CompaniesPage)
def list_companies(
    session: SessionDep,
    user_id: UserDep,
    logos: LogosDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    watched: bool | None = None,
    has_boards: bool | None = None,
    ats: Annotated[list[Ats] | None, Query()] = None,
    size: Annotated[list[str] | None, Query(max_length=20)] = None,
    category: Annotated[list[str] | None, Query(max_length=50)] = None,
    sort: CompanySort = CompanySort.NAME,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> CompaniesPage:
    """Companies with their approved boards and open postings.

    Sorted by name (case-insensitive), or by most open postings first and then by name.
    """
    by_roles = sort is CompanySort.ROLES
    order = "desc" if by_roles else "asc"
    after = None if cursor is None else cursors.decode(cursor, sort=sort.value, order=order)
    approved = AtsBoard.company_id == Company.id, AtsBoard.status.in_(APPROVED_STATUSES)
    boards = (
        select(func.count()).where(*approved).correlate(Company).scalar_subquery().label("boards")
    )
    per_company = (
        select(Posting.company_id, func.count().label("n"))
        .where(Posting.closed_at.is_(None), Posting.in_israel.is_(True))
        .group_by(Posting.company_id)
        .subquery()
    )
    postings = func.coalesce(per_company.c.n, 0)
    watching = exists().where(
        WatchedCompany.user_id == user_id, WatchedCompany.company_id == Company.id
    )
    stmt = select(
        Company.id,
        Company.name,
        Company.name_he,
        Company.domain,
        Company.size,
        Company.category,
        Company.company_number,
        _SORT_NAME.label("sort_name"),
        boards,
        postings.label("open_israel_postings"),
        watching.label("watched"),
    ).outerjoin(per_company, per_company.c.company_id == Company.id)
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
    if size:
        stmt = stmt.where(Company.size.in_(size))
    if category:
        stmt = stmt.where(Company.category.in_(category))
    if after is not None:
        count, name = _roles_position(str(after.value)) if by_roles else (0, str(after.value))
        later_name = tuple_(_SORT_NAME, Company.id) > tuple_(literal(name, type_=Text), after.id)
        stmt = stmt.where(
            or_(postings < count, and_(postings == count, later_name)) if by_roles else later_name
        )
    ordering = (postings.desc(), _SORT_NAME, Company.id) if by_roles else (_SORT_NAME, Company.id)
    found = session.execute(stmt.order_by(*ordering).limit(limit + 1)).all()
    page = found[:limit]
    next_cursor = None
    if len(found) > limit:
        tail = page[-1]
        value = f"{tail.open_israel_postings}:{tail.sort_name}" if by_roles else tail.sort_name
        next_cursor = cursors.encode(cursors.Cursor(sort.value, order, value, tail.id))
    return CompaniesPage(
        items=[
            CompanyRow(
                id=r.id,
                name=r.name,
                name_he=r.name_he,
                domain=r.domain,
                size=r.size,
                category=r.category,
                has_logo=logos.has(r.company_number),
                boards=r.boards,
                open_israel_postings=r.open_israel_postings,
                watched=r.watched,
            )
            for r in page
        ],
        next_cursor=next_cursor,
    )


_APPROVED_BOARD = exists().where(
    AtsBoard.company_id == Company.id, AtsBoard.status.in_(APPROVED_STATUSES)
)
_HAS_CAREERS_URL = func.nullif(func.btrim(Company.careers_url), "").is_not(None)


def _counts(column: InstrumentedAttribute[str | None]) -> Select[str | None, int]:
    return (
        select(column, func.count().label("n"))
        .where(column.is_not(None))
        .group_by(column)
        .order_by(func.count().desc(), column)
    )


@router.get("/companies/summary", response_model=CompaniesSummary)
def get_companies_summary(session: SessionDep, now: ClockDep) -> CompaniesSummary:
    """Totals for the coverage bar and the filters. Every company is in one coverage part."""
    total, board, careers_only = session.execute(
        select(
            func.count(),
            func.count().filter(_APPROVED_BOARD),
            func.count().filter(~_APPROVED_BOARD & _HAS_CAREERS_URL),
        ).select_from(Company)
    ).one()
    sizes = session.execute(_counts(Company.size)).all()
    categories = session.execute(_counts(Company.category)).all()
    changed = session.scalar(
        select(func.count(func.distinct(CompanyChange.company_id))).where(
            CompanyChange.at >= now - timedelta(days=7)
        )
    )
    return CompaniesSummary(
        total=total,
        coverage=CompanyCoverage(
            board=board, careers_only=careers_only, none=total - board - careers_only
        ),
        sizes=[ValueCount(value=str(v), count=n) for v, n in sizes],
        categories=[ValueCount(value=str(v), count=n) for v, n in categories],
        changed_last_7_days=changed or 0,
    )


@router.get(
    "/companies/{id}",
    response_model=CompanyDetail,
    responses={404: {"description": "No such company"}},
)
def get_company(id: int, session: SessionDep, user_id: UserDep, logos: LogosDep) -> CompanyDetail:
    """One company with its boards (never their private details) and its latest changes."""
    postings = (
        select(func.count())
        .where(
            Posting.company_id == Company.id,
            Posting.closed_at.is_(None),
            Posting.in_israel.is_(True),
        )
        .correlate(Company)
        .scalar_subquery()
    )
    watching = exists().where(
        WatchedCompany.user_id == user_id, WatchedCompany.company_id == Company.id
    )
    company = session.execute(
        select(Company, postings.label("open_israel_postings"), watching.label("watched")).where(
            Company.id == id
        )
    ).one_or_none()
    if company is None:
        raise HTTPException(status_code=404, detail="company not found")
    row = company.Company
    boards = session.execute(
        select(
            AtsBoard.id,
            AtsBoard.ats,
            AtsBoard.token,
            AtsBoard.status,
            AtsBoard.tier,
            AtsBoard.found_by,
            AtsBoard.match_score,
            AtsBoard.last_polled_at,
        )
        .where(AtsBoard.company_id == id)
        .order_by(AtsBoard.id)
    ).all()
    errors = latest_errors(session, (b.id for b in boards))
    changes = session.execute(
        select(CompanyChange)
        .where(CompanyChange.company_id == id)
        .order_by(CompanyChange.at.desc(), CompanyChange.id.desc())
        .limit(_CHANGES_SHOWN)
    ).scalars()
    return CompanyDetail(
        id=row.id,
        name=row.name,
        name_he=row.name_he,
        legal_name_he=row.legal_name_he,
        domain=row.domain,
        careers_url=row.careers_url,
        size=row.size,
        category=row.category,
        company_number=row.company_number,
        watched=company.watched,
        has_logo=logos.has(row.company_number),
        first_seen_at=row.first_seen_at,
        updated_at=row.updated_at,
        open_israel_postings=company.open_israel_postings,
        boards=[
            CompanyBoardOut(
                id=b.id,
                ats=b.ats,
                token=b.token,
                status=b.status,
                tier=b.tier,
                found_by=b.found_by,
                match_score=b.match_score,
                last_polled_at=b.last_polled_at,
                last_error=errors.get(b.id),
            )
            for b in boards
        ],
        changes=[
            CompanyChangeOut(
                field=c.field,
                old_value=c.old_value,
                new_value=c.new_value,
                source=c.source_key,
                at=c.at,
            )
            for c in changes
        ],
    )


@router.get(
    "/companies/{id}/logo",
    response_class=Response,
    responses={200: {"content": {"image/*": {}}}, 404: {"description": "No logo"}},
)
def get_company_logo(id: int, session: SessionDep, logos: LogosDep) -> FileResponse:
    """The company's logo from the techmap clone, cached for a day."""
    number = session.scalar(select(Company.company_number).where(Company.id == id))
    file = logos.path(number)
    if file is None:
        raise HTTPException(status_code=404, detail="no logo")
    return FileResponse(
        file, media_type=_LOGO_TYPES.get(file.suffix.lower()), headers=_LOGO_HEADERS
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
