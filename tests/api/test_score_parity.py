"""The score built in SQL equals ``score.score``; also checked through the endpoints."""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise, product
from types import SimpleNamespace

import pytest
from sqlalchemy import Boolean, DateTime, Float, Text, cast, literal, select
from sqlalchemy.engine import Connection

from job_radar.api.scoring import FactsColumns, ScoreSource, breakdown, score_sql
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
from tests.embed.support import angled, axis, put_posting_embedding, put_profile_embedding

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


def _expected(
    case: Case,
    first_seen: datetime,
    published: datetime | None,
    at: datetime,
    cv: float | None = None,
) -> float:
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
    return score(ScoreInput(verdict, when, cv, employer, False, None, False), at).total


def _sql_total(
    conn: Connection,
    case: Case,
    first_seen: datetime,
    published: datetime | None,
    cv: float | None = None,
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
        cv_similarity=cast(literal(cv, Float), Float),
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


_W = DEFAULT_WEIGHTS
_SPAN = _W.cv_ceiling - _W.cv_floor
SIMILARITIES: list[float | None] = [
    None,
    -0.3,
    0.0,
    _W.cv_floor - 0.1,
    _W.cv_floor - 0.001,
    _W.cv_floor,
    _W.cv_floor + 0.001,
    _W.cv_floor + _SPAN * 0.25,
    _W.cv_floor + _SPAN * 0.5,
    _W.cv_floor + _SPAN * 0.475,  # points land on a third decimal half
    _W.cv_floor + _SPAN * 0.3337,
    _W.cv_floor + _SPAN * 0.9999,
    _W.cv_ceiling,
    _W.cv_ceiling + 0.001,
    _W.cv_ceiling + 0.05,
    1.0,
]


def test_sql_total_matches_the_python_total_with_cv_similarities(migrated_db: MigratedDb) -> None:
    cases = [
        Case(Ats.GREENHOUSE, False, age, None, employer, facts)
        for age, employer, facts in product((0, 3.3), ("large", None), VERDICT_FACTS[:2])
    ]
    with migrated_db.owner.connect() as conn:
        for case, cv in product(cases, SIMILARITIES):
            first_seen = AS_OF - timedelta(days=case.age_days)
            expected = _expected(case, first_seen, None, AS_OF, cv)
            got = _sql_total(conn, case, first_seen, None, cv)
            assert abs(got - expected) <= 0.01 + 1e-9, (case, cv, expected, got)


def test_a_known_similarity_adds_the_expected_points() -> None:
    mid = _W.cv_floor + _SPAN / 2
    row = SimpleNamespace(
        role_family="backend",
        seniority="entry",
        min_years=1,
        ats="greenhouse",
        first_seen_at=AS_OF - timedelta(days=30),
        published_at=None,
        first_sync=False,
        employer_type=None,
        cv_similarity=mid,
    )
    with_cv = breakdown(row, DEFAULT_PROFILE, DEFAULT_WEIGHTS, AS_OF)
    row.cv_similarity = None
    without = breakdown(row, DEFAULT_PROFILE, DEFAULT_WEIGHTS, AS_OF)
    assert abs((with_cv.total - without.total) - _W.cv_max / 2) <= 0.01
    reasons = {f.factor.value: f.reason for f in without.factors}
    assert reasons["cv_match"] == "no CV match yet"


def test_breakdown_agrees_with_the_sql_total_across_similarities(migrated_db: MigratedDb) -> None:
    case = Case(Ats.GREENHOUSE, False, 2, None, "large", VERDICT_FACTS[0])
    first_seen = AS_OF - timedelta(days=case.age_days)
    with migrated_db.owner.connect() as conn:
        for cv in SIMILARITIES:
            row = SimpleNamespace(
                role_family="backend",
                seniority="entry",
                min_years=1,
                ats="greenhouse",
                first_seen_at=first_seen,
                published_at=None,
                first_sync=False,
                employer_type="large",
                cv_similarity=cv,
            )
            python_total = breakdown(row, DEFAULT_PROFILE, DEFAULT_WEIGHTS, AS_OF).total
            assert abs(_sql_total(conn, case, first_seen, None, cv) - python_total) <= 0.01, cv


def test_listed_scores_follow_seeded_similarities_and_sort_by_them(api: Api) -> None:
    base = now()
    api.pin(base)
    put_profile_embedding(api.db.owner, api.user_id, axis())
    sims: list[float | None] = [
        None,
        0.1,
        _W.cv_floor,
        _W.cv_floor + _SPAN * 0.3,
        _W.cv_ceiling,
        0.999,
    ]
    seeded: dict[int, float | None] = {}
    company = api.seed.company("Acme", employer_type="large")
    board = api.seed.board(company)
    api.seed.source_run(board, base - timedelta(days=40))
    first_seen = base - timedelta(days=20)
    for sim in sims:
        posting = api.seed.posting(company, board_id=board, first_seen_at=first_seen)
        api.seed.facts(posting, "backend", "entry", 1)
        if sim is not None:
            put_posting_embedding(api.db.owner, posting, angled(sim))
        seeded[posting] = sim
    rows = walk(api, "/jobs", tab="all", sort="score", limit=100)
    assert len(rows) == len(sims)
    case = Case(Ats.GREENHOUSE, False, 20, None, "large", VERDICT_FACTS[0])
    totals = []
    for row in rows:
        expected = _expected(case, first_seen, None, base, seeded[row["id"]])
        totals.append(expected)
        if abs(expected % 1 - 0.5) > 0.02:
            assert _accepts(expected, row["score"]), (seeded[row["id"]], expected, row["score"])
    assert all(a >= b - 0.01 for a, b in pairwise(totals))
    assert rows[0]["id"] == max((i for i, v in seeded.items() if v == 0.999))
    assert rows[-1]["id"] in {i for i, v in seeded.items() if v in (None, 0.1)}


def test_rows_of_another_model_or_another_user_do_not_count(api: Api) -> None:
    base = now()
    api.pin(base)
    company = api.seed.company("Acme", employer_type="large")
    posting = api.seed.posting(company, first_seen_at=base)
    api.seed.facts(posting, "backend", "entry", 1)
    before = api.get(f"/jobs/{posting}")["score_breakdown"]["total"]
    put_profile_embedding(api.db.owner, api.user_id, axis(), model="old-model")
    put_posting_embedding(api.db.owner, posting, axis(), model="old-model")
    other = api.seed.other_user()
    put_profile_embedding(api.db.owner, other, axis())
    put_posting_embedding(api.db.owner, posting, axis())
    assert api.get(f"/jobs/{posting}")["score_breakdown"]["total"] == before
    put_profile_embedding(api.db.owner, api.user_id, axis())
    after = api.get(f"/jobs/{posting}")["score_breakdown"]
    assert after["total"] == pytest.approx(before + _W.cv_max, abs=0.01)
