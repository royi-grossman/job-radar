"""The companies list: search, filters, counts and sort order."""

import pytest

from tests.api.support import Api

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
