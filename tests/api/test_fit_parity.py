"""The verdict built in SQL equals the classifier's ``fit`` for every input."""

from itertools import product

import pytest
from sqlalchemy import Text, literal, select
from sqlalchemy.engine import Connection

from job_radar.api.scoring import FactsColumns, fit_sql
from job_radar.classify.api import (
    DEFAULT_PROFILE,
    Facts,
    Method,
    Profile,
    RoleFamily,
    Seniority,
    fit,
)
from tests.conftest import MigratedDb

pytestmark = pytest.mark.integration

MAX_YEARS = DEFAULT_PROFILE.max_years
YEARS = [None, *range(MAX_YEARS + 3)]
PROFILES = {
    "default": DEFAULT_PROFILE,
    "one family": Profile(target_families=frozenset({RoleFamily.BACKEND}), max_years=MAX_YEARS),
    "zero years": Profile(target_families=DEFAULT_PROFILE.target_families, max_years=0),
}


def _sql_verdict(
    conn: Connection, family: RoleFamily, seniority: Seniority, years: int | None, profile: Profile
) -> str:
    columns = FactsColumns(
        role_family=literal(family.value, Text),
        seniority=literal(seniority.value, Text),
        min_years=literal(years),
    )
    return str(conn.execute(select(fit_sql(columns, profile))).scalar_one())


@pytest.mark.parametrize("name", list(PROFILES))
def test_every_combination_gets_the_same_verdict_as_fit(migrated_db: MigratedDb, name: str) -> None:
    profile = PROFILES[name]
    wrong = []
    with migrated_db.owner.connect() as conn:
        for family, seniority, years in product(RoleFamily, Seniority, YEARS):
            facts = Facts(family, years, seniority, Method.RULES, (), "t")
            expected = fit(facts, profile).value
            got = _sql_verdict(conn, family, seniority, years, profile)
            if got != expected:
                wrong.append((family, seniority, years, got, expected))
    assert wrong == []
