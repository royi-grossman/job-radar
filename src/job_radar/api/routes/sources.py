"""Sources: how each hiring system and the company dataset are doing."""

from datetime import timedelta
from typing import Any, Final

from fastapi import APIRouter
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on

from job_radar.api.board_sql import clean_error
from job_radar.api.deps import ClockDep, SessionDep
from job_radar.api.schemas import RunOut, SourceOut, Sources, TopicCount
from job_radar.companies.api import COMPANY_SOURCE_KEY
from job_radar.db.api import (
    AtsBoard,
    Company,
    Outbox,
    Posting,
    PostingSourceRow,
    RunStatus,
    SourceRun,
)
from job_radar.events.api import Topic
from job_radar.feeds.api import Ats

router = APIRouter(prefix="/api/v1")

KEYS: Final = (*(a.value for a in Ats), COMPANY_SOURCE_KEY)
WINDOW: Final = timedelta(days=7)
RECENT_RUNS: Final = 30
_FAILED: Final = (RunStatus.FAILED.value, RunStatus.BLOCKED.value)
_SUCCEEDED: Final = (RunStatus.OK.value, RunStatus.NOT_MODIFIED.value)


@router.get("/sources", response_model=Sources)
def get_sources(session: SessionDep, now: ClockDep) -> Sources:
    """One entry per hiring system and the company dataset, the latest runs and event counts.

    The run counts, ``items_new`` and ``last_error`` look at the last 7 days; the times of the
    last run and the last good run look at all of them.
    """
    since = now - WINDOW
    boards: dict[str, dict[str, int]] = {}
    for ats, status, count in session.execute(
        select(AtsBoard.ats, AtsBoard.status, func.count()).group_by(AtsBoard.ats, AtsBoard.status)
    ):
        boards.setdefault(ats, {})[status] = count
    postings: dict[str, dict[str, Any]] = {
        row.source_key: row._asdict()
        for row in session.execute(
            select(
                PostingSourceRow.source_key,
                func.count(func.distinct(PostingSourceRow.posting_id)).label("open"),
                func.count(func.distinct(PostingSourceRow.posting_id))
                .filter(Posting.in_israel.is_(True))
                .label("israel"),
            )
            .join(Posting, Posting.id == PostingSourceRow.posting_id)
            .where(PostingSourceRow.closed_at.is_(None), Posting.closed_at.is_(None))
            .group_by(PostingSourceRow.source_key)
        )
    }
    in_window = SourceRun.started_at >= since
    runs: dict[str, dict[str, Any]] = {
        row.source_key: row._asdict()
        for row in session.execute(
            select(
                SourceRun.source_key,
                func.count().filter(in_window).label("runs"),
                func.count().filter(in_window, SourceRun.status.in_(_FAILED)).label("failures"),
                func.coalesce(func.sum(SourceRun.items_new).filter(in_window), 0).label(
                    "items_new"
                ),
                func.max(SourceRun.started_at).label("last_run_at"),
                func.max(SourceRun.started_at)
                .filter(SourceRun.status.in_(_SUCCEEDED))
                .label("last_ok_at"),
            ).group_by(SourceRun.source_key)
        )
    }
    errors = {
        row.source_key: clean_error(row.error)
        for row in session.execute(
            select(SourceRun.source_key, SourceRun.error)
            .ext(distinct_on(SourceRun.source_key))
            .where(in_window, SourceRun.status.in_(_FAILED), SourceRun.error.is_not(None))
            .order_by(SourceRun.source_key, SourceRun.started_at.desc(), SourceRun.id.desc())
        )
    }
    recent = session.execute(
        select(
            SourceRun.id,
            SourceRun.source_key,
            Company.name.label("company_name"),
            SourceRun.status,
            SourceRun.http_status,
            SourceRun.items_new,
            SourceRun.started_at,
            SourceRun.finished_at,
            SourceRun.error,
        )
        .outerjoin(AtsBoard, AtsBoard.id == SourceRun.board_id)
        .outerjoin(Company, Company.id == AtsBoard.company_id)
        .order_by(SourceRun.started_at.desc(), SourceRun.id.desc())
        .limit(RECENT_RUNS)
    ).all()
    counts = {
        row.topic: row
        for row in session.execute(
            select(
                Outbox.topic,
                func.count().filter(Outbox.published_at.is_(None)).label("waiting"),
                func.count().filter(Outbox.published_at.is_not(None)).label("sent"),
            ).group_by(Outbox.topic)
        )
    }
    return Sources(
        sources=[_source(key, boards, postings, runs, errors) for key in KEYS],
        recent_runs=[
            RunOut(
                id=r.id,
                source=r.source_key,
                company_name=r.company_name,
                status=r.status,
                http_status=r.http_status,
                items_new=r.items_new,
                started_at=r.started_at,
                duration_ms=None
                if r.finished_at is None
                else round((r.finished_at - r.started_at).total_seconds() * 1000),
                error=clean_error(r.error),
            )
            for r in recent
        ],
        events=[
            TopicCount(
                topic=topic,
                waiting=counts[topic].waiting if topic in counts else 0,
                sent=counts[topic].sent if topic in counts else 0,
            )
            for topic in sorted({*(t.value for t in Topic), *counts})
        ],
    )


def _source(
    key: str,
    boards: dict[str, dict[str, int]],
    postings: dict[str, dict[str, Any]],
    runs: dict[str, dict[str, Any]],
    errors: dict[str, str | None],
) -> SourceOut:
    posted, ran = postings.get(key), runs.get(key)
    return SourceOut(
        key=key,
        boards=boards.get(key, {}),
        postings_open=posted["open"] if posted else 0,
        postings_israel=posted["israel"] if posted else 0,
        runs=ran["runs"] if ran else 0,
        failures=ran["failures"] if ran else 0,
        last_run_at=ran["last_run_at"] if ran else None,
        last_ok_at=ran["last_ok_at"] if ran else None,
        last_error=errors.get(key),
        items_new=ran["items_new"] if ran else 0,
    )
