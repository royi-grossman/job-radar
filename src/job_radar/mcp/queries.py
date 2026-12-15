"""The read-only queries behind the three tools: a constant number of statements per call."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Final
from zoneinfo import ZoneInfo

from sqlalchemy import Date, Text, case, cast, func, literal, or_, select
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session

from job_radar.api.jobs_sql import ISRAEL_TZ, posting_rows
from job_radar.classify.api import RoleFamily, Verdict
from job_radar.db.api import AppUser, Ats, AtsBoard, BoardStatus, Company, RunStatus, SourceRun
from job_radar.mcp.models import (
    BoardOut,
    CandidateOut,
    CompanyOut,
    CompanyResult,
    FailingBoard,
    PostingOut,
    SearchResult,
    SortBy,
    SourceHealth,
    SystemHealth,
)
from job_radar.profiles.api import effective_profile
from job_radar.score.api import DEFAULT_WEIGHTS

MAX_LIMIT: Final = 50
COMPANY_ROLES: Final = 10
CANDIDATES: Final = 10
MAX_ID: Final = 2**63 - 1
FAILING_SHOWN: Final = 20
_ISRAEL = ZoneInfo(ISRAEL_TZ)
_POLLED = (
    BoardStatus.OK.value,
    BoardStatus.STALE.value,
    BoardStatus.UNHEALTHY.value,
    BoardStatus.PAUSED.value,
)
_FAILING = (BoardStatus.UNHEALTHY.value, BoardStatus.PAUSED.value)
_GOOD_RUN = (RunStatus.OK.value, RunStatus.NOT_MODIFIED.value)


def like_pattern(text: str) -> str:
    """``%text%`` with the LIKE wildcards in ``text`` taken literally (escape character ``\\``)."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def israel_today(now: datetime) -> date:
    return now.astimezone(_ISRAEL).date()


def first_user_id(session: Session) -> int:
    user_id = session.scalar(select(AppUser.id).order_by(AppUser.id).limit(1))
    if user_id is None:
        raise RuntimeError("there is no app_user row; run the migrations")
    return int(user_id)


@dataclass(slots=True, frozen=True)
class Search:
    role_families: tuple[RoleFamily, ...] = ()
    verdict: Verdict | None = None
    company: str | None = None
    company_id: int | None = None
    opened_within_days: int | None = None
    text: str | None = None
    ats: Ats | None = None
    sort: SortBy = SortBy.SCORE
    limit: int = 10


def _posting(row: Row[Any]) -> PostingOut:
    return PostingOut(
        id=row.id,
        title=row.title,
        company=row.company_name,
        role_family=row.family,
        verdict=row.verdict,
        score=row.score,
        opened_on=row.opened_on,
        date_basis=row.date_basis,
        hiring_system=row.ats,
        url=row.url,
    )


def search_postings(session: Session, user_id: int, now: datetime, query: Search) -> SearchResult:
    """Open Israel postings matching ``query``: one count and one page, two statements."""
    profile = effective_profile(session, user_id)
    rows_of = posting_rows(user_id, profile, DEFAULT_WEIGHTS, now).subquery
    jobs = rows_of.c
    opened_at = func.coalesce(jobs.published_at, jobs.first_seen_at)
    opened_on = cast(func.timezone(literal(ISRAEL_TZ, type_=Text), opened_at), Date)
    where: list[Any] = [~jobs.closed, jobs.in_israel.is_(True)]
    if query.role_families:
        where.append(jobs.family.in_([f.value for f in query.role_families]))
    if query.verdict is not None:
        where.append(jobs.verdict == query.verdict.value)
    if query.company_id is not None:
        where.append(jobs.company_id == query.company_id)
    if query.company:
        where.append(jobs.company_name.ilike(like_pattern(query.company), escape="\\"))
    if query.text:
        where.append(jobs.title.ilike(like_pattern(query.text), escape="\\"))
    if query.ats is not None:
        where.append(jobs.ats == query.ats.value)
    if query.opened_within_days is not None:
        cutoff = israel_today(now) - timedelta(days=query.opened_within_days)
        where.append(opened_on >= cutoff)
    total = session.scalar(select(func.count()).select_from(rows_of).where(*where)) or 0
    order = (
        (jobs.score_total.desc(), jobs.id.desc())
        if query.sort is SortBy.SCORE
        else (opened_at.desc(), jobs.id.desc())
    )
    rows = session.execute(
        select(
            jobs.id,
            jobs.title,
            jobs.company_name,
            jobs.family,
            jobs.verdict,
            jobs.score,
            jobs.ats,
            jobs.url,
            opened_on.label("opened_on"),
            case((jobs.published_at.is_not(None), "published"), else_="first_seen").label(
                "date_basis"
            ),
        )
        .where(*where)
        .order_by(*order)
        .limit(query.limit)
    ).all()
    postings = [_posting(r) for r in rows]
    return SearchResult(total=total, returned=len(postings), postings=postings)


def get_company(session: Session, user_id: int, now: datetime, name_or_id: str) -> CompanyResult:
    """One company by id or name; several name matches give the candidates, none says so."""
    key = name_or_id.strip()
    matches = _find_companies(session, key) if key else ()
    if not matches:
        return CompanyResult(
            status="not_found", message=f"No company matches {key!r}. Try a shorter name."
        )
    if len(matches) > 1:
        return CompanyResult(
            status="ambiguous",
            candidates=[CandidateOut(id=c.id, name=c.name, domain=c.domain) for c in matches],
            message=(
                f"Several companies match (at most {CANDIDATES} are listed); call again with the "
                "id of the one you mean, or with more of the name."
            ),
        )
    company = matches[0]
    boards = session.execute(
        select(AtsBoard.ats, AtsBoard.status)
        .where(AtsBoard.company_id == company.id, AtsBoard.status.in_(_POLLED))
        .order_by(AtsBoard.ats, AtsBoard.id)
    ).all()
    roles = search_postings(
        session, user_id, now, Search(company_id=company.id, limit=COMPANY_ROLES)
    )
    return CompanyResult(
        status="found",
        message="Found.",
        company=CompanyOut(
            id=company.id,
            name=company.name,
            domain=company.domain,
            sector=company.category,
            boards=[BoardOut(hiring_system=b.ats, status=b.status) for b in boards],
            open_roles_in_israel=roles.total,
            roles=roles.postings,
        ),
    )


def _find_companies(session: Session, key: str) -> Sequence[Any]:
    columns = (Company.id, Company.name, Company.domain, Company.category)
    if key.isascii() and key.isdecimal() and int(key) <= MAX_ID:
        by_id = session.execute(select(*columns).where(Company.id == int(key))).all()
        if by_id:
            return by_id
    lowered = func.lower(key)
    pattern = like_pattern(key)
    exact = or_(func.lower(Company.name) == lowered, func.lower(Company.name_he) == lowered)
    partial = or_(
        Company.name.ilike(pattern, escape="\\"), Company.name_he.ilike(pattern, escape="\\")
    )
    rows = session.execute(
        select(*columns, exact.label("is_exact"))
        .where(partial)
        .order_by(exact.desc(), func.lower(Company.name), Company.id)
        .limit(CANDIDATES + 1)
    ).all()
    exact_rows = [r for r in rows if r.is_exact]
    return exact_rows or rows[:CANDIDATES]


def source_health(session: Session) -> SourceHealth:
    """Per hiring system: boards polled, healthy ones, failing ones and the last good poll."""
    healthy = func.count().filter(AtsBoard.status.not_in(_FAILING))
    failing = func.count().filter(AtsBoard.status.in_(_FAILING))
    per_system = {
        r.ats: r
        for r in session.execute(
            select(
                AtsBoard.ats,
                func.count().label("boards"),
                healthy.label("healthy"),
                failing.label("failing"),
            )
            .where(AtsBoard.status.in_(_POLLED))
            .group_by(AtsBoard.ats)
        )
    }
    last_ok_runs = session.execute(
        select(SourceRun.source_key, func.max(SourceRun.started_at))
        .where(SourceRun.source_key.in_([a.value for a in Ats]), SourceRun.status.in_(_GOOD_RUN))
        .group_by(SourceRun.source_key)
    )
    last_ok = {key: moment for key, moment in last_ok_runs}  # noqa: C416
    systems = [
        SystemHealth(
            hiring_system=ats.value,
            boards=per_system[ats.value].boards if ats.value in per_system else 0,
            healthy=per_system[ats.value].healthy if ats.value in per_system else 0,
            failing=per_system[ats.value].failing if ats.value in per_system else 0,
            last_successful_poll=last_ok.get(ats.value),
        )
        for ats in Ats
    ]
    bad = session.execute(
        select(
            AtsBoard.id,
            Company.name,
            AtsBoard.ats,
            AtsBoard.status,
            AtsBoard.consecutive_failures,
            AtsBoard.last_polled_at,
        )
        .join(Company, Company.id == AtsBoard.company_id)
        .where(AtsBoard.status.in_(_FAILING))
        .order_by(AtsBoard.consecutive_failures.desc(), AtsBoard.id)
        .limit(FAILING_SHOWN)
    ).all()
    return SourceHealth(
        systems=systems,
        failing_boards=[
            FailingBoard(
                board_id=b.id,
                company=b.name,
                hiring_system=b.ats,
                status=b.status,
                consecutive_failures=b.consecutive_failures,
                last_polled_at=b.last_polled_at,
            )
            for b in bad
        ],
        failing_total=sum(s.failing for s in systems),
    )
