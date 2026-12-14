"""The posting rows the jobs endpoints read: one query shape for lists, the drawer and counts."""

from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy import (
    Date,
    DateTime,
    Integer,
    Select,
    Subquery,
    Text,
    cast,
    exists,
    false,
    func,
    literal,
    select,
    true,
)

from job_radar.api.scoring import FactsColumns, ScoreSource, Sql, score_sql
from job_radar.classify.api import Profile
from job_radar.db.api import (
    AtsBoard,
    Company,
    GoldenLabel,
    Posting,
    PostingEmbedding,
    PostingFacts,
    PostingSourceRow,
    ProfileEmbedding,
    RunStatus,
    SourceRun,
    WatchedCompany,
    WatchedPosting,
)
from job_radar.embed.api import MODEL_NAME
from job_radar.score.api import ScoreWeights

ISRAEL_TZ: Final = "Asia/Jerusalem"

# The posting's board (golden postings have one source row each for now) and when that board
# first synced successfully; a posting first seen at or before that moment is part of the
# board's backlog, not new.
_FIRST_OK_RUN = (
    select(func.min(SourceRun.started_at))
    .where(SourceRun.board_id == PostingSourceRow.board_id, SourceRun.status == RunStatus.OK.value)
    .scalar_subquery()
)
_SOURCE = (
    select(
        PostingSourceRow.board_id.label("board_id"),
        PostingSourceRow.first_seen_at.label("source_first_seen_at"),
        AtsBoard.ats.label("ats"),
        _FIRST_OK_RUN.label("first_ok_at"),
    )
    .join(AtsBoard, AtsBoard.id == PostingSourceRow.board_id)
    .where(PostingSourceRow.posting_id == Posting.id)
    .order_by(PostingSourceRow.first_seen_at, PostingSourceRow.id)
    .limit(1)
    .lateral("src")
)
_FIRST_SYNC = func.coalesce(_SOURCE.c.source_first_seen_at <= _SOURCE.c.first_ok_at, false())
_FACTS = FactsColumns(
    func.coalesce(PostingFacts.role_family, "unknown"),
    func.coalesce(PostingFacts.seniority, "unknown"),
    PostingFacts.min_years,
)
_OPEN_ISRAEL = (Posting.closed_at.is_(None)) & (Posting.in_israel.is_(True))


@dataclass(slots=True, frozen=True)
class Rows:
    """The posting rows for one user, profile and moment, ready to filter and sort."""

    subquery: Subquery


def _israel_date(moment: Sql) -> Sql:
    return cast(func.timezone(literal(ISRAEL_TZ, type_=Text), moment), Date)


def posting_rows(user_id: int, profile: Profile, weights: ScoreWeights, as_of: datetime) -> Rows:
    """Every posting with its facts, verdict, score and the user's watch flags.

    Callers add the filters, the sort and the limit. ``as_of`` is the moment freshness and
    "today" are measured at.
    """
    # 1 - cosine distance; NULL when the posting or the CV has no vector for this model.
    cv_similarity = 1 - PostingEmbedding.embedding.cosine_distance(ProfileEmbedding.embedding)
    sources = ScoreSource(
        facts=_FACTS,
        ats=_SOURCE.c.ats,
        first_seen_at=Posting.first_seen_at,
        published_at=Posting.published_at,
        first_sync=_FIRST_SYNC,
        employer_type=Company.employer_type,
        cv_similarity=cv_similarity,
    )
    scored = score_sql(sources, profile, weights, as_of)
    now_moment = literal(as_of, type_=DateTime(timezone=True))
    stmt = (
        select(
            Posting.id.label("id"),
            Posting.title.label("title"),
            Posting.body_text.label("body_text"),
            Posting.location.label("location"),
            Posting.url.label("url"),
            Posting.apply_url.label("apply_url"),
            Posting.department.label("department"),
            Posting.first_seen_at.label("first_seen_at"),
            Posting.published_at.label("published_at"),
            Posting.closed_at.is_not(None).label("closed"),
            Posting.in_israel.label("in_israel"),
            Posting.company_id.label("company_id"),
            Company.name.label("company_name"),
            func.lower(func.coalesce(Company.name, "")).label("company_sort"),
            Company.employer_type.label("employer_type"),
            _SOURCE.c.ats.label("ats"),
            _FIRST_SYNC.label("first_sync"),
            PostingFacts.role_family.label("role_family"),
            PostingFacts.min_years.label("min_years"),
            PostingFacts.seniority.label("seniority"),
            PostingFacts.method.label("method"),
            PostingFacts.evidence.label("evidence"),
            PostingFacts.rules_version.label("rules_version"),
            PostingFacts.classified_at.label("classified_at"),
            PostingFacts.posting_id.is_(None).label("facts_missing"),
            func.coalesce(PostingFacts.role_family, "unknown").label("family"),
            cv_similarity.label("cv_similarity"),
            scored.verdict.label("verdict"),
            scored.total.label("score_total"),
            cast(func.floor(scored.total + 0.5), Integer).label("score"),
            (
                _OPEN_ISRAEL
                & ~_FIRST_SYNC
                & (_israel_date(Posting.first_seen_at) == _israel_date(now_moment))
            ).label("new_today"),
            exists()
            .where(
                WatchedCompany.user_id == user_id, WatchedCompany.company_id == Posting.company_id
            )
            .label("watched_company"),
            exists()
            .where(WatchedPosting.user_id == user_id, WatchedPosting.posting_id == Posting.id)
            .label("watched_posting"),
        )
        .select_from(Posting)
        .outerjoin(Company, Company.id == Posting.company_id)
        .outerjoin(PostingFacts, PostingFacts.posting_id == Posting.id)
        .outerjoin(
            PostingEmbedding,
            (PostingEmbedding.posting_id == Posting.id) & (PostingEmbedding.model == MODEL_NAME),
        )
        .outerjoin(
            ProfileEmbedding,
            (ProfileEmbedding.user_id == user_id) & (ProfileEmbedding.model == MODEL_NAME),
        )
        .outerjoin(_SOURCE, true())
    )
    return Rows(stmt.subquery("jobs"))


def label_of(user_id: int, posting_id: int) -> Select[str, str | None, int | None, datetime]:
    """The user's own label of one posting (skips are not labels)."""
    return select(
        GoldenLabel.verdict,
        GoldenLabel.role_family,
        GoldenLabel.min_years,
        GoldenLabel.labelled_at,
    ).where(
        GoldenLabel.user_id == user_id,
        GoldenLabel.posting_id == posting_id,
        GoldenLabel.verdict != "skipped",
    )
