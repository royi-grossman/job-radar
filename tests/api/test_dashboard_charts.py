"""The dashboard charts: role families, the funnel, top companies and publications."""

from datetime import UTC, datetime, timedelta

import pytest

from tests.api.support import Api, add_logo

pytestmark = pytest.mark.integration

# Noon in Israel (UTC+2 in winter); the days around it are Israel days too.
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)


def test_empty_charts_still_have_thirty_days(api: Api) -> None:
    api.pin(NOW)
    body = api.get("/dashboard/charts")
    assert set(body) == {"role_family", "funnel", "top_companies", "published"}
    assert body["role_family"] == []
    assert body["funnel"] == {"open": 0, "software": 0, "matches": 0}
    assert body["top_companies"] == []
    days = body["published"]
    assert len(days) == 30
    assert days[0] == {"date": "2026-11-12", "count": 0}
    assert days[-1] == {"date": "2026-12-11", "count": 0}
    assert all(d["count"] == 0 for d in days)


def test_counts_by_role_family_skip_closed_and_foreign_postings(api: Api) -> None:
    api.pin(NOW)
    company = api.seed.company("Acme")
    for family, count in (("backend", 3), ("data", 1)):
        for _ in range(count):
            api.seed.facts(api.seed.posting(company), role_family=family)
    api.seed.posting(company)  # no facts yet: unknown
    api.seed.facts(api.seed.posting(company, closed=True), role_family="backend")
    api.seed.facts(api.seed.posting(company, in_israel=False), role_family="backend")
    api.seed.facts(api.seed.posting(company, in_israel=None), role_family="backend")
    body = api.get("/dashboard/charts")
    assert body["role_family"] == [
        {"value": "backend", "count": 3},
        {"value": "data", "count": 1},
        {"value": "unknown", "count": 1},
    ]


def test_funnel_counts_matches_only_within_software_families(api: Api) -> None:
    api.pin(NOW)
    company = api.seed.company("Acme")
    for family in ("backend", "frontend", "full_stack"):
        api.seed.facts(api.seed.posting(company), role_family=family)
    # Software, but outside the profile's families or too senior: no match.
    api.seed.facts(api.seed.posting(company), role_family="devops")
    api.seed.facts(
        api.seed.posting(company), role_family="backend", seniority="senior", min_years=9
    )
    # Not software, whatever the verdict (generic is a fit for the profile).
    for family in ("product", "design", "other", "generic"):
        api.seed.facts(api.seed.posting(company), role_family=family)
    api.seed.posting(company)  # no facts: unknown family, never a match
    api.seed.facts(api.seed.posting(company, closed=True), role_family="backend")
    api.seed.facts(api.seed.posting(company, in_israel=False), role_family="backend")
    body = api.get("/dashboard/charts")
    assert body["funnel"] == {"open": 10, "software": 5, "matches": 3}


def test_top_companies_are_the_eight_with_most_open_postings(api: Api) -> None:
    api.pin(NOW)
    add_logo(api.techmap, "900")
    ids = []
    for i in range(10):
        company = api.seed.company(f"Co{i:02d}", number="900" if i == 9 else None)
        ids.append(company)
        for _ in range(i + 1):
            api.seed.posting(company)
        api.seed.posting(company, closed=True)  # never counted
    top = api.get("/dashboard/charts")["top_companies"]
    assert [c["name"] for c in top] == [f"Co{i:02d}" for i in range(9, 1, -1)]
    assert [c["count"] for c in top] == list(range(10, 2, -1))
    assert top[0] == {"id": ids[9], "name": "Co09", "has_logo": True, "count": 10}
    assert top[1]["has_logo"] is False


def test_ties_in_the_top_list_go_by_name(api: Api) -> None:
    api.pin(NOW)
    for name in ("beta", "Alpha"):
        api.seed.posting(api.seed.company(name))
    assert [c["name"] for c in api.get("/dashboard/charts")["top_companies"]] == ["Alpha", "beta"]


def test_published_uses_israel_days_and_fills_zeros(api: Api) -> None:
    api.pin(NOW)
    company = api.seed.company("Acme")
    first = datetime(2026, 11, 11, 22, 0, tzinfo=UTC)  # midnight at the start of Nov 12
    # 22:00 UTC on Dec 10 is exactly 00:00 on Dec 11 in Israel.
    api.seed.posting(company, published_at=datetime(2026, 12, 10, 22, 0, tzinfo=UTC))
    api.seed.posting(company, published_at=datetime(2026, 12, 10, 21, 59, tzinfo=UTC))
    api.seed.posting(company, published_at=NOW)
    api.seed.posting(company, published_at=first)
    api.seed.posting(company, published_at=first - timedelta(minutes=1))  # Nov 11: too old
    api.seed.posting(company, published_at=NOW, closed=True)  # closed postings count
    api.seed.posting(company, published_at=NOW, in_israel=False)
    api.seed.posting(company, first_seen_at=NOW)  # no publish date: left out
    days = {d["date"]: d["count"] for d in api.get("/dashboard/charts")["published"]}
    assert len(days) == 30
    assert days["2026-12-11"] == 3
    assert days["2026-12-10"] == 1
    assert days["2026-11-12"] == 1
    assert days["2026-12-05"] == 0
    assert sum(days.values()) == 5
