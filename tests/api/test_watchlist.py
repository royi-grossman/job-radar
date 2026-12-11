"""Watching companies and postings: idempotent, per user, visible in the next list call."""

import pytest
from sqlalchemy.orm import Session

from job_radar.watchlist.api import watch_company, watch_posting
from tests.api.support import Api

pytestmark = pytest.mark.integration


def _setup(api: Api) -> tuple[int, int]:
    company = api.seed.company("Acme")
    posting = api.seed.posting(company, board_id=api.seed.board(company))
    api.seed.facts(posting, "backend", "entry", 1)
    return company, posting


def _watched_company(api: Api, company: int) -> bool:
    rows = api.get("/companies")["items"]
    return bool(next(r for r in rows if r["id"] == company)["watched"])


def test_watching_a_company_twice_is_the_same_as_once(api: Api) -> None:
    company, posting = _setup(api)
    for _ in range(2):
        response = api.put(f"/companies/{company}/watch", {"watched": True})
        assert response.status_code == 200
        assert response.json() == {"watched": True}
    assert _watched_company(api, company) is True
    (row,) = api.jobs(tab="watchlist")["items"]
    assert row["id"] == posting
    assert api.seed.count("SELECT count(*) FROM core.watched_company") == 1


def test_unwatching_a_company_is_idempotent_and_visible(api: Api) -> None:
    company, _ = _setup(api)
    api.put(f"/companies/{company}/watch", {"watched": True})
    for _ in range(2):
        response = api.put(f"/companies/{company}/watch", {"watched": False})
        assert response.json() == {"watched": False}
    assert _watched_company(api, company) is False
    assert api.jobs(tab="watchlist")["items"] == []
    assert api.get("/companies", watched="true")["items"] == []


def test_watching_a_posting_twice_and_unwatching(api: Api) -> None:
    _, posting = _setup(api)
    for _ in range(2):
        assert api.put(f"/jobs/{posting}/watch", {"watched": True}).json() == {"watched": True}
    (row,) = api.jobs(tab="watchlist")["items"]
    assert row["watch_reasons"] == ["posting"]
    assert api.get(f"/jobs/{posting}")["watched"] is True
    for _ in range(2):
        assert api.put(f"/jobs/{posting}/watch", {"watched": False}).json() == {"watched": False}
    assert api.jobs(tab="watchlist")["items"] == []


def test_unknown_ids_are_404(api: Api) -> None:
    assert api.put("/companies/987654/watch", {"watched": True}).status_code == 404
    assert api.put("/jobs/987654/watch", {"watched": True}).status_code == 404
    assert api.seed.count("SELECT count(*) FROM core.watched_company") == 0


@pytest.mark.parametrize("body", [{}, {"watched": "maybe"}, {"watched": None}, []])
def test_bad_bodies_are_422(api: Api, body: object) -> None:
    company, _ = _setup(api)
    assert api.put(f"/companies/{company}/watch", body).status_code == 422


def test_another_users_rows_are_never_read_or_changed(api: Api) -> None:
    company, posting = _setup(api)
    other = api.seed.other_user()
    api.seed.watch_company(other, company)
    api.seed.watch_posting(other, posting)
    assert _watched_company(api, company) is False
    assert api.jobs(tab="watchlist")["items"] == []
    assert api.get(f"/jobs/{posting}")["watched"] is False
    # Unwatching as the API user leaves the other user's rows alone.
    api.put(f"/companies/{company}/watch", {"watched": False})
    api.put(f"/jobs/{posting}/watch", {"watched": False})
    assert (
        api.seed.count("SELECT count(*) FROM core.watched_company WHERE user_id = :u", u=other) == 1
    )
    assert (
        api.seed.count("SELECT count(*) FROM core.watched_posting WHERE user_id = :u", u=other) == 1
    )
    # Watching as the API user adds a row for the API user only.
    api.put(f"/companies/{company}/watch", {"watched": True})
    assert (
        api.seed.count("SELECT count(*) FROM core.watched_company WHERE user_id = :u", u=other) == 1
    )
    assert api.seed.count(
        "SELECT count(*) FROM core.watched_company WHERE user_id = :u", u=api.user_id
    ) == 1  # fmt: skip


def test_companies_count_and_filters_ignore_other_users(api: Api) -> None:
    company, _ = _setup(api)
    other = api.seed.other_user()
    api.seed.watch_company(other, company)
    assert api.get("/companies", watched="true")["items"] == []
    assert [r["id"] for r in api.get("/companies", watched="false")["items"]] == [company]


# The module functions, called directly (the endpoints do not commit for them).


def test_module_functions_return_whether_the_row_exists(api: Api) -> None:
    company, posting = _setup(api)
    user = api.user_id
    with Session(api.db.api) as session:
        assert watch_company(session, user, company, True) is True
        assert watch_company(session, user, company, True) is True
        assert watch_company(session, user, company, False) is False
        assert watch_company(session, user, company, False) is False
        assert watch_posting(session, user, posting, True) is True
        assert watch_posting(session, user, posting, False) is False
        session.rollback()
    assert api.seed.count("SELECT count(*) FROM core.watched_company") == 0


def test_module_functions_do_not_commit(api: Api) -> None:
    company, posting = _setup(api)
    with Session(api.db.api) as session:
        watch_company(session, api.user_id, company, True)
        watch_posting(session, api.user_id, posting, True)
        session.rollback()
    assert api.seed.count("SELECT count(*) FROM core.watched_company") == 0
    assert api.seed.count("SELECT count(*) FROM core.watched_posting") == 0


def test_module_functions_raise_lookup_error_for_unknown_ids(api: Api) -> None:
    with Session(api.db.api) as session:
        with pytest.raises(LookupError):
            watch_company(session, api.user_id, 987654, True)
        session.rollback()
        with pytest.raises(LookupError):
            watch_posting(session, api.user_id, 987654, True)
