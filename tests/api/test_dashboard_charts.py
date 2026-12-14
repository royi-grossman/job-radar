"""The dashboard charts: counts of open Israeli postings, four ways."""

from datetime import UTC, datetime, timedelta

import pytest

from tests.api.support import Api, add_logo

pytestmark = pytest.mark.integration

# Noon in Israel (UTC+2 in winter); the days around it are Israel days too.
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)


def test_empty_charts_still_have_thirty_days(api: Api) -> None:
    api.pin(NOW)
    body = api.get("/dashboard/charts")
    assert body["role_family"] == []
    assert body["verdict"] == []
    assert body["top_companies"] == []
    days = body["first_seen"]
    assert len(days) == 30
    assert days[0]["date"] == "2026-11-12"
    assert days[-1]["date"] == "2026-12-11"
    assert all(d["count"] == 0 for d in days)
    assert set(body) == {"role_family", "verdict", "top_companies", "first_seen"}


def test_counts_by_role_family_and_verdict_skip_closed_and_foreign_postings(api: Api) -> None:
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
    assert sum(v["count"] for v in body["verdict"]) == 5
    assert all(v["value"] in {"fit", "unfit", "unknown"} for v in body["verdict"])
    assert [v["count"] for v in body["verdict"]] == sorted(
        (v["count"] for v in body["verdict"]), reverse=True
    )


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


def test_first_seen_uses_israel_days_and_fills_zeros(api: Api) -> None:
    api.pin(NOW)
    company = api.seed.company("Acme")
    # 22:30 UTC on Dec 10 is 00:30 on Dec 11 in Israel.
    api.seed.posting(company, first_seen_at=datetime(2026, 12, 10, 22, 30, tzinfo=UTC))
    api.seed.posting(company, first_seen_at=datetime(2026, 12, 10, 21, 30, tzinfo=UTC))
    api.seed.posting(company, first_seen_at=NOW)
    api.seed.posting(company, first_seen_at=NOW - timedelta(days=29))
    api.seed.posting(company, first_seen_at=NOW - timedelta(days=31))  # too old
    api.seed.posting(company, first_seen_at=NOW, closed=True)
    api.seed.posting(company, first_seen_at=NOW, in_israel=False)
    days = {d["date"]: d["count"] for d in api.get("/dashboard/charts")["first_seen"]}
    assert days["2026-12-11"] == 2
    assert days["2026-12-10"] == 1
    assert days["2026-11-12"] == 1
    assert days["2026-12-05"] == 0
    assert sum(days.values()) == 4
