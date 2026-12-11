"""The score built in SQL equals ``score.score``; also checked through the endpoints."""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise, product

import pytest
from sqlalchemy import Boolean, DateTime, Text, literal, select
from sqlalchemy.engine import Connection

from job_radar.api.scoring import FactsColumns, ScoreSource, score_sql
from job_radar.classify.api import DEFAULT_PROFILE, Facts, Method, RoleFamily, Seniority, fit
from job_radar.feeds.api import Ats
from job_radar.score.api import (
    DEFAULT_WEIGHTS,
    EmployerType,
    ScoreInput,
    freshness_date,
    score,
)
from tests.api.support import Api, now, walk
from tests.conftest import MigratedDb

pytestmark = pytest.mark.integration

# (role family, seniority, min years) giving fit, unknown and unfit.
VERDICT_FACTS = [
    (RoleFamily.BACKEND, Seniority.ENTRY, 1),
    (RoleFamily.BACKEND, Seniority.UNKNOWN, None),
    (RoleFamily.BACKEND, Seniority.SENIOR, None),
]
EMPLOYERS: list[str | None] = [*(t.value for t in EmployerType), None, "mystery"]
AGES = [0, 0.5, 1, 2.5, 6.9, 7, 8, 10]
AS_OF = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


@dataclass(slots=True)
class Case:
    ats: Ats
    first_sync: bool
    age_days: float
    published_offset_days: float | None  # published this many days before first_seen
    employer: str | None
    facts: tuple[RoleFamily, Seniority, int | None]


def _cases() -> list[Case]:
    cases = [
        Case(ats, sync, age, offset, "large", VERDICT_FACTS[0])
        for ats, sync, age, offset in product(Ats, (True, False), AGES, (None, 0.0, 3.0, -1.0))
    ]
    cases += [
        Case(Ats.GREENHOUSE, False, 1, None, employer, facts)
        for employer, facts in product(EMPLOYERS, VERDICT_FACTS)
    ]
    return cases


def _published(case: Case, first_seen: datetime) -> datetime | None:
    if case.published_offset_days is None:
        return None
    return first_seen - timedelta(days=case.published_offset_days)


def _expected(case: Case, first_seen: datetime, published: datetime | None, at: datetime) -> float:
    family, seniority, years = case.facts
    verdict = fit(Facts(family, years, seniority, Method.RULES, (), "t"), DEFAULT_PROFILE)
    try:
        employer: EmployerType | None = EmployerType(case.employer or "")
    except ValueError:
        employer = None
    when = freshness_date(
        ats=case.ats,
        first_seen_at=first_seen,
        published_at=published,
        seen_in_first_sync=case.first_sync,
    )
    return score(ScoreInput(verdict, when, None, employer, False, None, False), at).total


def _sql_total(
    conn: Connection, case: Case, first_seen: datetime, published: datetime | None
) -> float:
    family, seniority, years = case.facts
    source = ScoreSource(
        facts=FactsColumns(
            role_family=literal(family.value, Text),
            seniority=literal(seniority.value, Text),
            min_years=literal(years),
        ),
        ats=literal(case.ats.value, Text),
        first_seen_at=literal(first_seen, DateTime(timezone=True)),
        published_at=literal(published, DateTime(timezone=True)),
        first_sync=literal(case.first_sync, Boolean),
        employer_type=literal(case.employer, Text),
    )
    columns = score_sql(source, DEFAULT_PROFILE, DEFAULT_WEIGHTS, AS_OF)
    return float(conn.execute(select(columns.total)).scalar_one())


def test_sql_total_matches_the_python_total_on_a_grid(migrated_db: MigratedDb) -> None:
    cases = _cases()
    with migrated_db.owner.connect() as conn:
        for case in cases:
            first_seen = AS_OF - timedelta(days=case.age_days)
            published = _published(case, first_seen)
            expected = _expected(case, first_seen, published, AS_OF)
            got = _sql_total(conn, case, first_seen, published)
            assert abs(got - expected) <= 0.01, (case, expected, got)


def test_future_published_dates_and_a_first_seen_in_the_future(migrated_db: MigratedDb) -> None:
    case = Case(Ats.GREENHOUSE, True, -2, None, "large", VERDICT_FACTS[0])
    first_seen = AS_OF + timedelta(days=2)
    with migrated_db.owner.connect() as conn:
        for published in (None, first_seen + timedelta(days=1), first_seen - timedelta(days=1)):
            expected = _expected(case, first_seen, published, AS_OF)
            assert abs(_sql_total(conn, case, first_seen, published) - expected) <= 0.01


def _accepts(expected: float, listed: int) -> bool:
    return listed == math.floor(expected + 0.5)


def test_list_score_is_the_half_up_whole_number_of_the_total(api: Api) -> None:
    base = now()
    api.pin(base)
    seeded: dict[int, tuple[Case, datetime, datetime | None]] = {}
    for case in _cases()[::3]:
        company = api.seed.company(f"C{len(seeded)}", employer_type=case.employer)
        board = api.seed.board(company, case.ats.value)
        first_seen = base - timedelta(days=case.age_days)
        published = _published(case, first_seen)
        api.seed.source_run(
            board, first_seen if case.first_sync else first_seen - timedelta(days=30)
        )
        posting = api.seed.posting(
            company, board_id=board, first_seen_at=first_seen, published_at=published
        )
        family, seniority, years = case.facts
        api.seed.facts(posting, family.value, seniority.value, years)
        seeded[posting] = (case, first_seen, published)
    rows = walk(api, "/jobs", tab="all", sort="score", limit=100)
    assert len(rows) == len(seeded)
    totals = []
    for row in rows:
        case, first_seen, published = seeded[row["id"]]
        expected = _expected(case, first_seen, published, base)
        totals.append(expected)
        if abs(expected % 1 - 0.5) > 0.01:  # skip totals next to a .5
            assert _accepts(expected, row["score"]), (case, expected, row["score"])
    assert all(a >= b - 0.01 for a, b in pairwise(totals))
