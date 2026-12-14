"""The dashboard counts and the health check."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from job_radar.api.deps import ClockDep, LogosDep, ProfileDep, SessionDep, UserDep, WeightsDep
from job_radar.api.jobs_sql import posting_rows
from job_radar.api.routes.companies import APPROVED_STATUSES
from job_radar.api.schemas import Dashboard, DashboardCharts, Health
from job_radar.classify.api import Verdict
from job_radar.db.api import AtsBoard, Company, Posting

router = APIRouter(prefix="/api/v1")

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
    """Open Israeli postings by role family and verdict, the top companies, new per day."""
    del session, user_id, profile, weights, logos, now
    return DashboardCharts(role_family=[], verdict=[], top_companies=[], first_seen=[])


@router.get("/health", response_model=Health, responses={503: {"description": "No database"}})
def get_health(request: Request) -> Health | JSONResponse:
    """Ok when the database answers."""
    try:
        with request.app.state.engine.connect() as conn:
            conn.execute(_HEALTH)
    except SQLAlchemyError:
        return JSONResponse({"status": "database unavailable"}, status_code=503)
    return Health(status="ok")
