"""Fit and score as SQL, so lists can sort and filter by them, and as Python for the drawer.

The SQL must give what ``classify.fit`` and ``score.score`` give; tests compare them on grids.
Factors that are not built yet (warm path, funding, open outreach) are zero.
"""

import math
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import (
    DateTime,
    Float,
    Integer,
    Numeric,
    Text,
    and_,
    case,
    cast,
    false,
    func,
    literal,
    null,
    or_,
)
from sqlalchemy.sql.elements import ColumnElement

from job_radar.classify.api import (
    Facts,
    Method,
    Profile,
    RoleFamily,
    Seniority,
    Verdict,
    fit,
)
from job_radar.feeds.api import Ats
from job_radar.score.api import (
    EmployerType,
    ScoreBreakdown,
    ScoreInput,
    ScoreWeights,
    freshness_date,
    score,
)

__all__ = [
    "FactsColumns",
    "ScoreColumns",
    "ScoreSource",
    "Sql",
    "breakdown",
    "fit_sql",
    "round_score",
    "score_sql",
]

# Column attributes and expressions both go here; SQLAlchemy has no one type for them.
Sql = Any

_SECONDS_PER_DAY: Final = 86400.0


@dataclass(slots=True, frozen=True)
class FactsColumns:
    """The three fact columns fit depends on; any of them may be NULL (no facts yet)."""

    role_family: Sql
    seniority: Sql
    min_years: Sql


@dataclass(slots=True, frozen=True)
class ScoreSource:
    """Everything the score reads, as SQL expressions."""

    facts: FactsColumns
    ats: Sql
    first_seen_at: Sql
    published_at: Sql
    first_sync: Sql
    employer_type: Sql
    cv_similarity: Sql  # cosine similarity of CV and posting (float), NULL without vectors


@dataclass(slots=True, frozen=True)
class ScoreColumns:
    """The score as SQL: the verdict, each factor that has points, and the unrounded total."""

    verdict: Sql
    verdict_points: Sql
    freshness_points: Sql
    employer_points: Sql
    cv_points: Sql
    total: Sql


def _text(value: str) -> Sql:
    return literal(value, type_=Text)


def _points(value: float) -> Sql:
    return literal(Decimal(str(round(value, 2))), type_=Numeric)


def _rounded(value: Sql) -> Sql:
    """``round(x, 2)`` as numeric, like ``round_points`` in the score module."""
    return func.round(cast(value, Numeric), 2)


def fit_sql(columns: FactsColumns, profile: Profile) -> ColumnElement[str]:
    """``fit`` / ``unknown`` / ``unfit`` exactly as ``classify.fit`` decides it.

    A posting without facts counts as role family unknown and seniority unknown.
    """
    family = func.coalesce(columns.role_family, _text(RoleFamily.UNKNOWN.value))
    seniority = func.coalesce(columns.seniority, _text(Seniority.UNKNOWN.value))
    years = cast(columns.min_years, Integer)
    targets = sorted(f.value for f in profile.target_families)
    accepted = sorted(level.value for level in profile.seniority)
    unfit = _text(Verdict.UNFIT.value)
    too_many_years = (
        false()
        if profile.max_years is None
        else and_(years.is_not(None), years > profile.max_years)
    )
    return case(
        (
            and_(seniority != Seniority.UNKNOWN.value, seniority.not_in(accepted)),
            unfit,
        ),
        (too_many_years, unfit),
        (and_(years.is_not(None), years < profile.min_years), unfit),
        (family == RoleFamily.UNKNOWN.value, _text(Verdict.UNKNOWN.value)),
        (family.not_in(targets), unfit),
        (
            or_(years.is_not(None), seniority != Seniority.UNKNOWN.value),
            _text(Verdict.FIT.value),
        ),
        else_=_text(Verdict.UNKNOWN.value),
    )


def score_sql(
    sources: ScoreSource, profile: Profile, weights: ScoreWeights, as_of: datetime
) -> ScoreColumns:
    """The verdict and score columns, with freshness measured at ``as_of``."""
    verdict = fit_sql(sources.facts, profile)
    verdict_points = case(
        (verdict == Verdict.FIT.value, _points(weights.verdict_fit)),
        (verdict == Verdict.UNKNOWN.value, _points(weights.verdict_unknown)),
        else_=_points(weights.verdict_unfit),
    )
    # The freshness date rule of the score module, in SQL.
    date = case(
        (~sources.first_sync, sources.first_seen_at),
        (sources.ats == Ats.COMEET.value, null()),
        (
            and_(
                sources.published_at.is_not(None),
                sources.published_at <= sources.first_seen_at,
            ),
            sources.published_at,
        ),
        else_=null(),
    )
    seconds = func.extract("epoch", literal(as_of, type_=DateTime(timezone=True)) - date)
    age_days = cast(seconds, Float) / _SECONDS_PER_DAY
    decayed = weights.freshness_max * func.greatest(0.0, 1 - age_days / weights.freshness_days)
    freshness = case(
        (date.is_(None), _points(0)),
        (age_days <= 0, _points(weights.freshness_max)),
        else_=_rounded(decayed),
    )
    employer = case(
        *(
            (sources.employer_type == kind.value, _points(points))
            for kind, points in weights.employer_type.items()
        ),
        else_=_points(0),
    )
    similarity = sources.cv_similarity
    fraction = (similarity - weights.cv_floor) / (weights.cv_ceiling - weights.cv_floor)
    cv = case(
        (similarity.is_(None), _points(0)),
        else_=_rounded(weights.cv_max * func.least(1.0, func.greatest(0.0, fraction))),
    )
    return ScoreColumns(
        verdict=verdict,
        verdict_points=verdict_points,
        freshness_points=freshness,
        employer_points=employer,
        cv_points=cv,
        total=_rounded(verdict_points + freshness + employer + cv),
    )


def round_score(total: float | Decimal) -> int:
    """The whole number shown in lists: halves round up (the SQL side does the same)."""
    return math.floor(float(total) + 0.5)


def breakdown(row: Any, profile: Profile, weights: ScoreWeights, as_of: datetime) -> ScoreBreakdown:
    """The explainable score of one posting.

    ``row`` is any object with ``role_family``, ``seniority``, ``min_years`` (None when facts
    are missing), ``ats``, ``first_seen_at``, ``published_at``, ``first_sync``,
    ``employer_type`` and optionally ``cv_similarity`` (None or missing: no CV match yet).
    """
    facts = Facts(
        RoleFamily(row.role_family or RoleFamily.UNKNOWN),
        row.min_years,
        Seniority(row.seniority or Seniority.UNKNOWN),
        Method.NONE,
        (),
        "",
    )
    try:
        board_ats = Ats(row.ats) if row.ats else Ats.GREENHOUSE
    except ValueError:
        board_ats = Ats.GREENHOUSE
    try:
        employer = EmployerType(row.employer_type) if row.employer_type else None
    except ValueError:
        employer = None
    when = freshness_date(
        ats=board_ats,
        first_seen_at=row.first_seen_at,
        published_at=row.published_at,
        seen_in_first_sync=row.first_sync,
    )
    inputs = ScoreInput(fit(facts, profile), when, row.cv_similarity, employer, False, None, False)
    return score(inputs, as_of, weights)
