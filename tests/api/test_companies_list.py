"""The companies list: search, filters, counts and sort order."""

import base64
import json
from typing import Any

import pytest

from tests.api.support import Api, walk

pytestmark = pytest.mark.integration

ROW_KEYS = {"id", "name", "name_he", "domain", "boards", "open_israel_postings", "watched"}


def test_row_counts_and_sort_order(api: Api) -> None:
    zed = api.seed.company("zed labs", domain="zed.test")
    acme = api.seed.company("Acme", name_he="אקמה", domain="acme.test")
    bee = api.seed.company("bee")
    for status in ("ok", "stale", "unhealthy", "paused", "pending_review", "off"):
        api.seed.board(acme, status=status)
    board = api.seed.board(zed, "lever")
    for _ in range(2):
        api.seed.posting(zed, board_id=board)
    api.seed.posting(zed, board_id=board, closed=True)
    api.seed.posting(zed, board_id=board, in_israel=False)
    api.seed.watch_company(api.user_id, bee)
    rows = api.get("/companies")["items"]
    assert [r["name"] for r in rows] == ["Acme", "bee", "zed labs"]
    assert all(set(r) >= ROW_KEYS for r in rows)
    by_name = {r["name"]: r for r in rows}
    assert by_name["Acme"]["boards"] == 4
    assert by_name["Acme"]["name_he"] == "אקמה"
    assert by_name["Acme"]["domain"] == "acme.test"
    assert by_name["zed labs"]["boards"] == 1
    assert by_name["zed labs"]["open_israel_postings"] == 2
    assert by_name["bee"]["boards"] == 0
    assert by_name["bee"]["watched"] is True
    assert by_name["Acme"]["watched"] is False
    assert acme


def test_search_is_a_case_insensitive_substring_of_either_name(api: Api) -> None:
    api.seed.company("Acme Robotics")
    api.seed.company("Other", name_he="חברת בדיקה")
    api.seed.company("Nothing")
    assert [r["name"] for r in api.get("/companies", q="ROBOT")["items"]] == ["Acme Robotics"]
    assert [r["name"] for r in api.get("/companies", q="בדיק")["items"]] == ["Other"]
    assert api.get("/companies", q="zzz")["items"] == []


def test_filters_watched_has_boards_and_ats(api: Api) -> None:
    a = api.seed.company("A")
    b = api.seed.company("B")
    c = api.seed.company("C")
    api.seed.board(a, "greenhouse")
    api.seed.board(b, "lever")
    api.seed.board(c, "lever", status="pending_review")
    api.seed.watch_company(api.user_id, b)

    def names(**params: str | list[str]) -> list[str]:
        return [r["name"] for r in api.get("/companies", **params)["items"]]

    assert names(watched="true") == ["B"]
    assert names(watched="false") == ["A", "C"]
    assert names(has_boards="true") == ["A", "B"]
    assert names(has_boards="false") == ["C"]
    assert names(ats="lever") == ["B"]
    assert names(ats=["lever", "greenhouse"]) == ["A", "B"]


def test_search_treats_percent_and_underscore_literally(api: Api) -> None:
    api.seed.company("100% Cloud")
    api.seed.company("Plain")
    api.seed.company("a_b")
    api.seed.company("axb")
    assert [r["name"] for r in api.get("/companies", q="%")["items"]] == ["100% Cloud"]
    assert [r["name"] for r in api.get("/companies", q="a_b")["items"]] == ["a_b"]
    assert len(api.get("/companies", q="")["items"]) == 4


def _roles_fixture(api: Api) -> list[int]:
    """Companies with tied counts and tied names; their ids in the order of ``sort=roles``."""
    counts = [("beta", 1), ("Zed", 2), ("Alpha", 1), ("none: b", 0), ("Beta", 1), ("None: A", 0),
              ("big", 10)]  # fmt: skip
    ids = []
    for name, count in counts:
        company = api.seed.company(name)
        for _ in range(count):
            api.seed.posting(company)
        ids.append(company)
    beta, zed, alpha, none_b, beta_2, none_a, big = ids
    # Closed, abroad and unplaced postings do not count.
    api.seed.posting(alpha, closed=True)
    api.seed.posting(alpha, in_israel=False)
    api.seed.posting(alpha, in_israel=None)
    return [big, zed, alpha, beta, beta_2, none_a, none_b]


def test_sort_by_roles_puts_most_open_postings_first(api: Api) -> None:
    expected = _roles_fixture(api)
    rows = api.get("/companies", sort="roles")["items"]
    assert [r["id"] for r in rows] == expected
    assert [r["open_israel_postings"] for r in rows] == [10, 2, 1, 1, 1, 0, 0]


@pytest.mark.parametrize("limit", [1, 2])
def test_paging_by_roles_has_no_gaps_or_repeats(api: Api, limit: int) -> None:
    expected = _roles_fixture(api)
    rows = walk(api, "/companies", sort="roles", limit=limit)
    assert [r["id"] for r in rows] == expected


def _cursor(**changes: Any) -> str:
    body = {"sort": "roles", "order": "desc", "value": "1:acme", "id": 1, "as_of": None, **changes}
    return base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")


BAD_ROLES_CURSORS = [
    "%%%",
    _cursor(value="acme"),
    _cursor(value=":acme"),
    _cursor(value="-1:acme"),
    _cursor(value="1.5:acme"),
    _cursor(value="²:acme"),
    _cursor(value="1234567890:acme"),
    _cursor(value="1:a\x00b"),
    _cursor(value="1:\ud800"),  # half of a character pair, which is not valid text
    _cursor(value=1),
    _cursor(sort=["roles"]),
    _cursor(order={}),
    _cursor(id="1"),
]


@pytest.mark.parametrize("cursor", BAD_ROLES_CURSORS)
def test_a_bad_roles_cursor_gives_the_usual_error(api: Api, cursor: str) -> None:
    usual = api.client.get("/api/v1/jobs", params={"cursor": "%%%"})
    response = api.client.get("/api/v1/companies", params={"sort": "roles", "cursor": cursor})
    assert response.status_code == usual.status_code == 400
    assert response.json() == usual.json()


def test_a_cursor_from_the_other_sort_gives_400(api: Api) -> None:
    _roles_fixture(api)
    for sort, other in (("name", "roles"), ("roles", "name")):
        cursor = api.get("/companies", sort=sort, limit=1)["next_cursor"]
        response = api.client.get("/api/v1/companies", params={"sort": other, "cursor": cursor})
        assert response.status_code == 400
        assert response.json() == {"detail": "the cursor belongs to a list sorted another way"}
    assert api.client.get("/api/v1/companies", params={"sort": "size"}).status_code == 422
