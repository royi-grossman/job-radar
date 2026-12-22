"""The jobs list: tabs, filters, row shape and postings without facts."""

from datetime import datetime, timedelta
from typing import Any

import pytest

from tests.api.support import Api, days_ago

pytestmark = pytest.mark.integration

ROW_KEYS = {
    "id", "title", "company", "location", "abroad", "ats", "url", "first_seen_at", "published_at",
    "closed", "role_family", "min_years", "seniority", "method", "verdict", "score",
    "new_today", "watch_reasons", "facts_missing",
}  # fmt: skip


def _posting(
    api: Api, company: int, board: int, *, family: str, seniority: str = "entry", **kwargs: Any
) -> int:
    years = kwargs.pop("min_years", None)
    posting = api.seed.posting(company, board_id=board, **kwargs)
    api.seed.facts(posting, role_family=family, seniority=seniority, min_years=years)
    return posting


def test_row_has_the_documented_fields(api: Api) -> None:
    company = api.seed.company("Acme")
    board = api.seed.board(company, "lever")
    posting = _posting(api, company, board, family="backend", min_years=1, title="Dev")
    page = api.jobs(tab="all")
    assert set(page) >= {"items", "next_cursor", "as_of"}
    assert page["next_cursor"] is None
    (row,) = page["items"]
    assert set(row) >= ROW_KEYS
    assert row["id"] == posting
    assert row["company"] == {"id": company, "name": "Acme"}
    assert row["ats"] == "lever"
    assert row["verdict"] == "fit"
    assert row["role_family"] == "backend"
    assert row["min_years"] == 1
    assert row["closed"] is False
    assert row["facts_missing"] is False
    assert isinstance(row["score"], int)
    assert isinstance(row["watch_reasons"], list)


def test_for_me_is_the_default_and_holds_target_families_with_fit_or_unknown(api: Api) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    fit = _posting(api, company, board, family="backend", min_years=1)
    unknown = _posting(api, company, board, family="full_stack", seniority="unknown")
    _posting(api, company, board, family="backend", seniority="senior")  # unfit
    _posting(api, company, board, family="qa", min_years=1)  # not a target family
    _posting(api, company, board, family="unknown", seniority="unknown")  # unknown family
    assert set(api.job_ids()) == {fit, unknown}
    assert set(api.job_ids(tab="for_me")) == {fit, unknown}


def test_all_holds_every_posting_matching_the_filters(api: Api) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    ids = {
        _posting(api, company, board, family="backend", min_years=1),
        _posting(api, company, board, family="backend", seniority="senior"),
        _posting(api, company, board, family="qa", min_years=1),
        _posting(api, company, board, family="unknown", seniority="unknown"),
    }
    assert set(api.job_ids(tab="all")) == ids


def test_closed_and_non_israeli_postings_need_their_include_filters(api: Api) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    open_il = _posting(api, company, board, family="backend", min_years=1)
    closed = _posting(api, company, board, family="backend", min_years=1, closed=True)
    abroad = _posting(
        api, company, board, family="backend", min_years=1, in_israel=False, location="Berlin"
    )
    both = _posting(
        api, company, board, family="backend", min_years=1, closed=True, in_israel=False
    )
    assert set(api.job_ids(tab="all")) == {open_il}
    assert set(api.job_ids(tab="all", include_closed="true")) == {open_il, closed}
    assert set(api.job_ids(tab="all", include_abroad="true")) == {open_il, abroad}
    everything = api.job_ids(tab="all", include_closed="true", include_abroad="true")
    assert set(everything) == {open_il, closed, abroad, both}
    closed_row = next(
        r for r in api.jobs(tab="all", include_closed="true")["items"] if r["id"] == closed
    )
    assert closed_row["closed"] is True


def test_filters_by_verdict_role_family_company_ats_and_seen_dates(api: Api) -> None:
    acme = api.seed.company("Acme")
    other = api.seed.company("Other")
    gh = api.seed.board(acme, "greenhouse")
    lv = api.seed.board(other, "lever")
    a = _posting(api, acme, gh, family="backend", min_years=1, first_seen_at=days_ago(10))
    b = _posting(api, other, lv, family="qa", min_years=1, first_seen_at=days_ago(1))
    c = _posting(api, acme, gh, family="backend", seniority="senior", first_seen_at=days_ago(1))
    assert set(api.job_ids(tab="all", verdict="fit")) == {a}
    assert set(api.job_ids(tab="all", verdict=["fit", "unfit"])) == {a, b, c}
    assert set(api.job_ids(tab="all", role_family="qa")) == {b}
    assert set(api.job_ids(tab="all", role_family=["qa", "backend"])) == {a, b, c}
    assert set(api.job_ids(tab="all", company_id=other)) == {b}
    assert set(api.job_ids(tab="all", ats="lever")) == {b}
    assert set(api.job_ids(tab="all", ats=["lever", "greenhouse"])) == {a, b, c}
    since = days_ago(5).date().isoformat()
    until = days_ago(5).date().isoformat()
    assert set(api.job_ids(tab="all", seen_since=since)) == {b, c}
    assert set(api.job_ids(tab="all", seen_until=until)) == {a}


def test_posting_without_facts_is_not_on_for_me_and_has_unknown_verdict(api: Api) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    bare = api.seed.posting(company, board_id=board)
    classified = _posting(api, company, board, family="backend", min_years=1)
    all_rows = {r["id"]: r for r in api.jobs(tab="all")["items"]}
    assert set(all_rows) == {bare, classified}
    row = all_rows[bare]
    assert row["facts_missing"] is True
    assert row["verdict"] == "unknown"
    assert row["role_family"] in (None, "unknown")
    assert row["method"] in (None, "none")
    assert all_rows[classified]["facts_missing"] is False
    assert api.job_ids(tab="for_me") == [classified]
    assert api.job_ids(tab="watchlist") == []


def test_watchlist_tab_shows_postings_without_facts(api: Api) -> None:
    watched = api.seed.company("Watched")
    plain = api.seed.company("Plain")
    board = api.seed.board(watched)
    other_board = api.seed.board(plain)
    api.seed.watch_company(api.user_id, watched)
    from_company = api.seed.posting(watched, board_id=board)
    api.seed.posting(watched, board_id=board, closed=True)
    by_hand = api.seed.posting(plain, board_id=other_board, closed=True, in_israel=False)
    api.seed.watch_posting(api.user_id, by_hand)

    rows = {r["id"]: r for r in api.jobs(tab="watchlist")["items"]}

    assert set(rows) == {from_company, by_hand}
    assert all(r["facts_missing"] and r["verdict"] == "unknown" for r in rows.values())
    assert set(api.job_ids(tab="watchlist", verdict="unknown")) == {from_company, by_hand}
    assert set(api.job_ids(tab="watchlist", role_family="unknown")) == {from_company, by_hand}
    assert api.job_ids(tab="watchlist", verdict="fit") == []
    assert api.job_ids(tab="for_me") == []


def test_watchlist_tab_shows_watched_companies_at_every_verdict(api: Api) -> None:
    watched = api.seed.company("Watched")
    plain = api.seed.company("Plain")
    wb = api.seed.board(watched)
    pb = api.seed.board(plain)
    api.seed.watch_company(api.user_id, watched)
    fit = _posting(api, watched, wb, family="backend", min_years=1)
    unfit = _posting(api, watched, wb, family="backend", seniority="senior")
    off_family = _posting(api, watched, wb, family="qa", min_years=1)
    _posting(api, plain, pb, family="backend", min_years=1)
    closed = _posting(api, watched, wb, family="backend", min_years=1, closed=True)
    abroad = _posting(api, watched, wb, family="backend", min_years=1, in_israel=False)
    rows = {r["id"]: r for r in api.jobs(tab="watchlist")["items"]}
    assert set(rows) == {fit, unfit, off_family}
    assert all(r["watch_reasons"] == ["company"] for r in rows.values())
    assert closed not in rows
    assert abroad not in rows


def test_watchlist_tab_shows_hand_added_postings_even_closed_or_abroad(api: Api) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    plain_open = _posting(api, company, board, family="backend", min_years=1)
    closed = _posting(api, company, board, family="backend", min_years=1, closed=True)
    abroad = _posting(api, company, board, family="qa", min_years=1, in_israel=False)
    _posting(api, company, board, family="backend", min_years=1)  # not watched
    for posting in (plain_open, closed, abroad):
        api.seed.watch_posting(api.user_id, posting)
    rows = {r["id"]: r for r in api.jobs(tab="watchlist")["items"]}
    assert set(rows) == {plain_open, closed, abroad}
    assert all(r["watch_reasons"] == ["posting"] for r in rows.values())
    assert rows[closed]["closed"] is True


def test_watch_reasons_has_both_when_company_and_posting_are_watched(api: Api) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    both = _posting(api, company, board, family="backend", min_years=1)
    api.seed.watch_company(api.user_id, company)
    api.seed.watch_posting(api.user_id, both)
    (row,) = api.jobs(tab="watchlist")["items"]
    assert row["id"] == both
    assert row["watch_reasons"] == ["company", "posting"]


def test_watchlist_ignores_other_users_watches(api: Api) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    posting = _posting(api, company, board, family="backend", min_years=1)
    other = api.seed.other_user()
    api.seed.watch_company(other, company)
    api.seed.watch_posting(other, posting)
    assert api.job_ids(tab="watchlist") == []


BAD_QUERIES: list[dict[str, Any]] = [
    {"tab": "nope"},
    {"limit": 0},
    {"limit": 101},
    {"sort": "x"},
    {"order": "up"},
    {"verdict": "x"},
    {"seen_since": "yesterday"},
    {"ats": "taleo"},
    {"role_family": "wizard"},
]


@pytest.mark.parametrize("params", BAD_QUERIES)
def test_bad_query_values_are_rejected(api: Api, params: dict[str, Any]) -> None:
    response = api.client.get("/api/v1/jobs", params=params)
    assert response.status_code == 422


def test_limit_caps_the_page_and_gives_a_cursor(api: Api) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    for _ in range(5):
        _posting(api, company, board, family="backend", min_years=1)
    page = api.jobs(tab="all", limit=2)
    assert len(page["items"]) == 2
    assert page["next_cursor"] is not None


def test_watch_reasons_is_a_list_on_every_tab(api: Api) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    posting = _posting(api, company, board, family="backend", min_years=1)
    api.seed.watch_company(api.user_id, company)
    for tab in ("for_me", "all", "watchlist"):
        (row,) = api.jobs(tab=tab)["items"]
        assert row["id"] == posting
        assert row["watch_reasons"] == ["company"]
    other = api.seed.company("Other")
    plain = _posting(api, other, api.seed.board(other), family="backend", min_years=1)
    rows = {r["id"]: r for r in api.jobs(tab="all")["items"]}
    assert rows[plain]["watch_reasons"] == []


def test_filters_apply_to_hand_added_postings_on_the_watchlist(api: Api) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    fit = _posting(api, company, board, family="backend", min_years=1, closed=True)
    unfit = _posting(api, company, board, family="backend", seniority="senior", closed=True)
    api.seed.watch_posting(api.user_id, fit)
    api.seed.watch_posting(api.user_id, unfit)
    assert {r["id"] for r in api.jobs(tab="watchlist")["items"]} == {fit, unfit}
    assert {r["id"] for r in api.jobs(tab="watchlist", verdict="fit")["items"]} == {fit}


def test_a_posting_without_a_source_row_has_no_ats(api: Api) -> None:
    company = api.seed.company()
    posting = api.seed.posting(company)
    api.seed.facts(posting)
    (row,) = api.jobs(tab="all")["items"]
    assert row["ats"] is None


def test_timestamps_carry_a_utc_offset(api: Api) -> None:
    company = api.seed.company()
    _posting(api, company, api.seed.board(company), family="backend", min_years=1)
    page = api.jobs(tab="all")
    assert datetime.fromisoformat(page["as_of"]).utcoffset() == timedelta(0)
    assert datetime.fromisoformat(page["items"][0]["first_seen_at"]).utcoffset() == timedelta(0)


def test_abroad_is_true_only_when_the_posting_is_known_to_be_outside_israel(api: Api) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    expected = {
        _posting(api, company, board, family="backend", in_israel=in_israel): in_israel is False
        for in_israel in (True, False, None)
    }
    rows = api.jobs(tab="all", include_abroad="true")["items"]
    assert {r["id"]: r["abroad"] for r in rows} == expected
    for posting, abroad in expected.items():
        assert api.get(f"/jobs/{posting}")["abroad"] is abroad
