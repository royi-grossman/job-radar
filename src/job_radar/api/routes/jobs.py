"""Jobs: the list with its three tabs, the drawer and watching a posting by hand."""

import logging
from collections.abc import Sequence
from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from rapidfuzz import fuzz, utils
from sqlalchemy import DateTime, Numeric, Text, and_, func, literal, not_, or_, select, tuple_
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session

from job_radar.api import cursor as cursors
from job_radar.api.deps import (
    ClockDep,
    LocalDataDep,
    LogosDep,
    ProfileDep,
    SessionDep,
    UserDep,
    WeightsDep,
)
from job_radar.api.jobs_sql import ISRAEL_TZ, Rows, label_of, posting_rows
from job_radar.api.local_data import read_insight
from job_radar.api.schemas import (
    EvidenceItem,
    FactorOut,
    JobDrawer,
    JobInsights,
    JobRow,
    JobsPage,
    JobText,
    LabelOut,
    Order,
    ScoreBreakdownOut,
    SimilarJob,
    Sort,
    Tab,
    WatchBody,
    WatchResult,
)
from job_radar.api.scoring import breakdown
from job_radar.classify.api import (
    MappedText,
    Profile,
    RoleFamily,
    Verdict,
    normalise_with_map,
    original_range,
)
from job_radar.db.api import Company, Posting, PostingFacts
from job_radar.feeds.api import Ats
from job_radar.score.api import ScoreWeights
from job_radar.watchlist.api import watch_posting

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1")

SIMILAR_JOBS = 5

_KEY_TYPES: dict[str, Any] = {"score": Numeric, "date": DateTime(timezone=True), "company": Text}
_DEFAULT_ORDER = {Sort.SCORE: Order.DESC, Sort.DATE: Order.DESC, Sort.COMPANY: Order.ASC}


def _watch_reasons(row: Row[Any]) -> list[str]:
    reasons = []
    if row.watched_company:
        reasons.append("company")
    if row.watched_posting:
        reasons.append("posting")
    return reasons


def job_row(row: Row[Any]) -> dict[str, Any]:
    """The fields every posting row has, from a row of ``posting_rows``."""
    missing = row.facts_missing
    return {
        "id": row.id,
        "title": row.title,
        "company": None
        if row.company_id is None
        else {"id": row.company_id, "name": row.company_name},
        "location": row.location,
        "abroad": row.in_israel is False,
        "ats": row.ats,
        "url": row.url,
        "first_seen_at": row.first_seen_at,
        "published_at": row.published_at,
        "closed": row.closed,
        "role_family": None if missing else row.role_family,
        "min_years": None if missing else row.min_years,
        "seniority": None if missing else row.seniority,
        "method": None if missing else row.method,
        "verdict": row.verdict,
        "score": row.score,
        "new_today": row.new_today,
        "watch_reasons": _watch_reasons(row),
        "facts_missing": missing,
    }


def _map_evidence(posting_id: int, row: Row[Any]) -> list[EvidenceItem]:
    """The stored evidence with offsets moved from the normalised text to the original."""
    originals = {"title": row.title, "body": row.body_text}
    mapped: dict[str, MappedText] = {}
    items: list[EvidenceItem] = []
    for raw in row.evidence or []:
        field = str(raw.get("field", ""))
        start: int | None = None
        end: int | None = None
        try:
            if field not in mapped:
                mapped[field] = normalise_with_map(originals[field])
            start, end = original_range(mapped[field], int(raw["start"]), int(raw["end"]))
            if mapped[field].text[int(raw["start"]) : int(raw["end"])] != raw["text"]:
                # The posting text changed after it was classified.
                start = end = None
                raise ValueError("stale offsets")
        except (KeyError, TypeError, ValueError):
            # Show the evidence without a highlight; the id is enough to find the posting.
            log.warning("evidence of posting %s could not be mapped to its text", posting_id)
        items.append(
            EvidenceItem(
                fact=str(raw.get("fact", "")),
                field=field,
                text=str(raw.get("text", "")),
                start=start,
                end=end,
            )
        )
    return items


def load_drawer(
    session: Session,
    user_id: int,
    posting_id: int,
    profile: Profile,
    weights: ScoreWeights,
    as_of: datetime,
) -> JobDrawer | None:
    """Everything about one posting for this user at ``as_of``; None when it does not exist."""
    jobs = posting_rows(user_id, profile, weights, as_of).subquery
    row = session.execute(select(jobs).where(jobs.c.id == posting_id)).one_or_none()
    if row is None:
        return None
    label = session.execute(label_of(user_id, posting_id)).one_or_none()
    score = breakdown(row, profile, weights, as_of)
    return JobDrawer(
        **job_row(row),
        as_of=as_of,
        department=row.department,
        apply_url=row.apply_url,
        text=JobText(title=row.title, body=row.body_text),
        evidence=_map_evidence(posting_id, row),
        rules_version=row.rules_version,
        classified_at=row.classified_at,
        score_breakdown=ScoreBreakdownOut(
            total=score.total,
            factors=[
                FactorOut(factor=f.factor.value, points=f.points, reason=f.reason)
                for f in score.factors
            ],
        ),
        watched=row.watched_posting,
        label=None
        if label is None
        else LabelOut(
            verdict=label.verdict,
            role_family=label.role_family,
            min_years=label.min_years,
            labelled_at=label.labelled_at,
        ),
    )


def _filters(
    rows: Rows,
    *,
    tab: Tab,
    profile: Profile,
    verdicts: list[Verdict] | None,
    families: list[RoleFamily] | None,
    company_id: int | None,
    ats: list[Ats] | None,
    seen_since: date | None,
    seen_until: date | None,
    include_closed: bool,
    include_abroad: bool,
) -> list[Any]:
    j = rows.subquery.c
    defaults = []
    if not include_closed:
        defaults.append(not_(j.closed))
    if not include_abroad:
        defaults.append(j.in_israel.is_(True))
    where: list[Any] = []
    match tab:
        case Tab.FOR_ME:
            targets = sorted(f.value for f in profile.target_families)
            where += [
                *defaults,
                j.family.in_(targets),
                j.verdict.in_([Verdict.FIT.value, Verdict.UNKNOWN.value]),
            ]
        case Tab.WATCHLIST:
            # Hand-added postings show whatever their state; a watched company's follow the
            # normal defaults. Postings the classifier has not seen yet are listed too.
            where.append(or_(j.watched_posting, and_(j.watched_company, *defaults)))
        case Tab.ALL:
            where += defaults
    if verdicts:
        where.append(j.verdict.in_([v.value for v in verdicts]))
    if families:
        where.append(j.family.in_([f.value for f in families]))
    if company_id is not None:
        where.append(j.company_id == company_id)
    if ats:
        where.append(j.ats.in_([a.value for a in ats]))
    local_day = func.date(func.timezone(literal(ISRAEL_TZ, type_=Text), j.first_seen_at))
    if seen_since is not None:
        where.append(local_day >= seen_since)
    if seen_until is not None:
        where.append(local_day <= seen_until)
    return where


@router.get("/jobs", response_model=JobsPage)
def list_jobs(
    session: SessionDep,
    user_id: UserDep,
    profile: ProfileDep,
    weights: WeightsDep,
    now: ClockDep,
    tab: Tab = Tab.FOR_ME,
    verdict: Annotated[list[Verdict] | None, Query()] = None,
    role_family: Annotated[list[RoleFamily] | None, Query()] = None,
    company_id: int | None = None,
    ats: Annotated[list[Ats] | None, Query()] = None,
    seen_since: date | None = None,
    seen_until: date | None = None,
    include_closed: bool = False,
    include_abroad: bool = False,
    sort: Sort = Sort.SCORE,
    order: Order | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> JobsPage:
    """Postings of one tab, filtered, sorted and paged with a cursor."""
    direction = order or _DEFAULT_ORDER[sort]
    after = None if cursor is None else cursors.decode(cursor, sort=sort, order=direction)
    as_of = now if after is None or after.as_of is None else after.as_of
    rows = posting_rows(user_id, profile, weights, as_of)
    j = rows.subquery.c
    key = {Sort.SCORE: j.score_total, Sort.DATE: j.first_seen_at, Sort.COMPANY: j.company_sort}[
        sort
    ]
    where = _filters(
        rows,
        tab=tab,
        profile=profile,
        verdicts=verdict,
        families=role_family,
        company_id=company_id,
        ats=ats,
        seen_since=seen_since,
        seen_until=seen_until,
        include_closed=include_closed,
        include_abroad=include_abroad,
    )
    if after is not None:
        position = tuple_(key, j.id)
        last = tuple_(literal(after.value, type_=_KEY_TYPES[sort]), after.id)
        where.append(position > last if direction is Order.ASC else position < last)
    ordering = (key.asc(), j.id.asc()) if direction is Order.ASC else (key.desc(), j.id.desc())
    found = session.execute(
        select(rows.subquery).where(*where).order_by(*ordering).limit(limit + 1)
    ).all()
    page, more = found[:limit], len(found) > limit
    next_cursor = None
    if more:
        tail = page[-1]
        value = {Sort.SCORE: tail.score_total, Sort.DATE: tail.first_seen_at}.get(
            sort, tail.company_sort
        )
        next_cursor = cursors.encode(
            cursors.Cursor(sort.value, direction.value, value, tail.id, as_of)
        )
    return JobsPage(
        items=[JobRow(**job_row(r)) for r in page], next_cursor=next_cursor, as_of=as_of
    )


@router.get("/jobs/{id}", response_model=JobDrawer)
def get_job(
    id: int,
    session: SessionDep,
    user_id: UserDep,
    profile: ProfileDep,
    weights: WeightsDep,
    now: ClockDep,
    as_of: datetime | None = None,
) -> JobDrawer:
    """The drawer: the posting's original text, evidence, score breakdown, watch and label.

    Scored at ``as_of`` (an aware time; the list's ``as_of`` keeps both in agreement).
    """
    if as_of is not None and as_of.utcoffset() is None:
        raise HTTPException(status_code=422, detail="as_of must include a UTC offset")
    drawer = load_drawer(session, user_id, id, profile, weights, as_of or now)
    if drawer is None:
        raise HTTPException(status_code=404, detail="posting not found")
    return drawer


@router.get(
    "/jobs/{id}/insights",
    response_model=JobInsights,
    responses={404: {"description": "No such posting"}},
)
def get_job_insights(
    id: int, session: SessionDep, logos: LogosDep, local_dir: LocalDataDep
) -> JobInsights:
    """Similar open Israeli postings, and the written model assessment when there is one.

    Similar means the same role family (none when it is not known), best title match first,
    at most one per company and five in all.
    """
    posting = session.execute(
        select(Posting.title, PostingFacts.role_family)
        .outerjoin(PostingFacts, PostingFacts.posting_id == Posting.id)
        .where(Posting.id == id)
    ).one_or_none()
    if posting is None:
        raise HTTPException(status_code=404, detail="posting not found")
    candidates: Sequence[Any] = []
    if posting.role_family is not None and posting.role_family != RoleFamily.UNKNOWN.value:
        candidates = session.execute(
            select(
                Posting.id,
                Posting.title,
                Company.id.label("company_id"),
                Company.name.label("company_name"),
                Company.company_number,
            )
            .join(PostingFacts, PostingFacts.posting_id == Posting.id)
            .join(Company, Company.id == Posting.company_id)
            .where(
                Posting.id != id,
                Posting.closed_at.is_(None),
                Posting.in_israel.is_(True),
                PostingFacts.role_family == posting.role_family,
            )
        ).all()
    ranked = sorted(
        ((_title_score(posting.title, c.title), c) for c in candidates),
        key=lambda pair: (-pair[0], pair[1].id),
    )
    similar: list[SimilarJob] = []
    companies: set[int] = set()
    for score, c in ranked:
        if c.company_id in companies:
            continue
        companies.add(c.company_id)
        similar.append(
            SimilarJob(
                id=c.id,
                title=c.title,
                company_name=c.company_name,
                company_id=c.company_id,
                has_logo=logos.has(c.company_number),
                score=score,
            )
        )
        if len(similar) == SIMILAR_JOBS:
            break
    return JobInsights(similar=similar, model=read_insight(local_dir, id))


def _title_score(a: str, b: str) -> int:
    """How alike two titles are, 0 to 100, ignoring case, punctuation and word order."""
    return round(fuzz.token_sort_ratio(a, b, processor=utils.default_process))


@router.put("/jobs/{id}/watch", response_model=WatchResult)
def put_job_watch(
    id: int,
    body: WatchBody,
    session: SessionDep,
    user_id: UserDep,
) -> WatchResult:
    try:
        watched = watch_posting(session, user_id, id, body.watched)
    except LookupError:
        raise HTTPException(status_code=404, detail="posting not found") from None
    return WatchResult(watched=watched)
