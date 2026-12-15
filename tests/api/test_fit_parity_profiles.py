"""The SQL verdict equals ``fit`` for the new profile fields too (seniority, min and max years)."""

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

FAMILIES = DEFAULT_PROFILE.target_families
YEARS = [None, *range(12)]
PROFILES = {
    "default": DEFAULT_PROFILE,
    "senior only": Profile(FAMILIES, frozenset({Seniority.SENIOR}), 0, None),
    "mid and senior": Profile(FAMILIES, frozenset({Seniority.MID, Seniority.SENIOR}), 0, None),
    "all levels no max": Profile(
        FAMILIES, frozenset(set(Seniority) - {Seniority.UNKNOWN}), 0, None
    ),
    "entry no max": Profile(FAMILIES, frozenset({Seniority.ENTRY}), 0, None),
    "min years": Profile(FAMILIES, frozenset({Seniority.MID, Seniority.SENIOR}), 3, 8),
    "min equals max": Profile(
        frozenset({RoleFamily.BACKEND}), frozenset({Seniority.ENTRY, Seniority.MID}), 2, 2
    ),
    "zero max": Profile(FAMILIES, frozenset({Seniority.ENTRY}), 0, 0),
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
