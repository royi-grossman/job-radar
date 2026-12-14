"""The dashboard counts and the health check."""

from datetime import datetime, time, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Date, Text, cast, func, literal, select
from sqlalchemy.exc import SQLAlchemyError

from job_radar.api.deps import ClockDep, LogosDep, ProfileDep, SessionDep, UserDep, WeightsDep
from job_radar.api.jobs_sql import ISRAEL_TZ, posting_rows
from job_radar.api.routes.companies import APPROVED_STATUSES
from job_radar.api.schemas import (
    Dashboard,
    DashboardCharts,
    DayCount,
    Health,
    TopCompany,
    ValueCount,
)
from job_radar.classify.api import Verdict
from job_radar.db.api import AtsBoard, Company, Posting, PostingFacts

router = APIRouter(prefix="/api/v1")

ISRAEL: Final = ZoneInfo(ISRAEL_TZ)
DAYS: Final = 30
TOP_COMPANIES: Final = 8

_COMPANIES = select(func.count()).select_from(Company)
_APPROVED_BOARDS = (
    select(func.count()).select_from(AtsBoard).where(AtsBoard.status.in_(APPROVED_STATUSES))
)
_OPEN_ISRAEL = (
    select(func.count())
    .select_from(Posting)
    .where(Posting.closed_at.is_(None), Posting.in_israel.is_(True))
)
_HEALTH = select(1)


@router.get("/dashboard", response_model=Dashboard)
def get_dashboard(
    session: SessionDep,
    user_id: UserDep,
    profile: ProfileDep,
    weights: WeightsDep,
    now: ClockDep,
) -> Dashboard:
    """Totals for the top of the dashboard; "today" is the Israel calendar day."""
    as_of = now
    jobs = posting_rows(user_id, profile, weights, as_of).subquery.c
    today = session.execute(
        select(
            func.count().filter(jobs.new_today),
            func.count().filter(jobs.new_today & (jobs.verdict == Verdict.FIT.value)),
        )
    ).one()
    return Dashboard(
        companies=session.scalar(_COMPANIES) or 0,
        approved_boards=session.scalar(_APPROVED_BOARDS) or 0,
        open_israel_postings=session.scalar(_OPEN_ISRAEL) or 0,
        new_today=today[0],
        fit_today=today[1],
        as_of=as_of,
    )


@router.get("/dashboard/charts", response_model=DashboardCharts)
def get_dashboard_charts(
    session: SessionDep,
    user_id: UserDep,
    profile: ProfileDep,
    weights: WeightsDep,
    logos: LogosDep,
    now: ClockDep,
) -> DashboardCharts:
    """Open Israeli postings by role family and verdict, the top companies, new per day.

    ``first_seen`` has one entry for each of the last 30 Israel days, today last.
    """
    open_israel = Posting.closed_at.is_(None), Posting.in_israel.is_(True)
    family = func.coalesce(PostingFacts.role_family, "unknown")
    families = session.execute(
        select(family, func.count())
        .select_from(Posting)
        .outerjoin(PostingFacts, PostingFacts.posting_id == Posting.id)
        .where(*open_israel)
        .group_by(family)
        .order_by(func.count().desc(), family)
    ).all()
    jobs = posting_rows(user_id, profile, weights, now).subquery.c
    verdicts = session.execute(
        select(jobs.verdict, func.count())
        .where(~jobs.closed, jobs.in_israel.is_(True))
        .group_by(jobs.verdict)
        .order_by(func.count().desc(), jobs.verdict)
    ).all()
    top = session.execute(
        select(Company.id, Company.name, Company.company_number, func.count())
        .select_from(Posting)
        .join(Company, Company.id == Posting.company_id)
        .where(*open_israel)
        .group_by(Company.id)
        .order_by(func.count().desc(), func.lower(Company.name), Company.id)
        .limit(TOP_COMPANIES)
    ).all()
    today = now.astimezone(ISRAEL).date()
    first_day = today - timedelta(days=DAYS - 1)
    local_day = cast(func.timezone(literal(ISRAEL_TZ, type_=Text), Posting.first_seen_at), Date)
    per_day = dict(
        session.execute(
            select(local_day, func.count())
            .where(
                *open_israel,
                Posting.first_seen_at >= datetime.combine(first_day, time.min, tzinfo=ISRAEL),
            )
            .group_by(local_day)
        ).all()
    )
    return DashboardCharts(
        role_family=[ValueCount(value=value, count=count) for value, count in families],
        verdict=[ValueCount(value=value, count=count) for value, count in verdicts],
        top_companies=[
            TopCompany(id=cid, name=name, has_logo=logos.has(number), count=count)
            for cid, name, number, count in top
        ],
        first_seen=[
            DayCount(date=day, count=per_day.get(day, 0))
            for day in (first_day + timedelta(days=n) for n in range(DAYS))
        ],
    )


@router.get("/health", response_model=Health, responses={503: {"description": "No database"}})
def get_health(request: Request) -> Health | JSONResponse:
    """Ok when the database answers."""
    try:
        with request.app.state.engine.connect() as conn:
            conn.execute(_HEALTH)
    except SQLAlchemyError:
        return JSONResponse({"status": "database unavailable"}, status_code=503)
    return Health(status="ok")
