"""Cursor paging: every row once, in order, stable while data changes; bad cursors give 400."""

import base64
import json
from datetime import datetime
from typing import Any

import pytest

from tests.api.support import Api, days_ago, now

pytestmark = pytest.mark.integration

SORTS = [("score", "desc"), ("score", "asc"), ("date", "desc"), ("date", "asc"),
         ("company", "asc"), ("company", "desc")]  # fmt: skip


def _fill(api: Api) -> list[int]:
    """A list with many ties (same date, same verdict) and some spread."""
    ids = []
    tied = days_ago(2)
    for n in range(4):
        company = api.seed.company(f"Company {chr(65 + n)}")
        board = api.seed.board(company)
        for k in range(6):
            posting = api.seed.posting(
                company,
                board_id=board,
                first_seen_at=tied if k < 3 else days_ago(k + n),
                title=f"Job {n}-{k}",
            )
            if k % 3 == 0:
                api.seed.facts(posting, "backend", "entry", 1)
            elif k % 3 == 1:
                api.seed.facts(posting, "backend", "unknown", None)
            else:
                api.seed.facts(posting, "backend", "senior", None)
            ids.append(posting)
    return ids


def _page(api: Api, **params: Any) -> dict[str, Any]:
    return api.jobs(tab="all", **params)


def _check_order(rows: list[dict[str, Any]], sort: str, order: str) -> None:
    keys: list[Any]
    if sort == "score":
        keys = [r["score"] for r in rows]
    elif sort == "date":
        keys = [datetime.fromisoformat(r["first_seen_at"]) for r in rows]
    else:
        keys = [r["company"]["name"].lower() for r in rows]
    ordered = sorted(keys, reverse=order == "desc")
    assert keys == ordered


@pytest.mark.parametrize(("sort", "order"), SORTS)
def test_paging_returns_every_row_exactly_once_in_order(api: Api, sort: str, order: str) -> None:
    ids = _fill(api)
    whole = _page(api, sort=sort, order=order, limit=100)
    assert whole["next_cursor"] is None
    assert sorted(r["id"] for r in whole["items"]) == sorted(ids)
    _check_order(whole["items"], sort, order)
    collected: list[int] = []
    cursor = None
    as_ofs = set()
    while True:
        extra: dict[str, str] = {} if cursor is None else {"cursor": cursor}
        page = _page(api, sort=sort, order=order, limit=5, **extra)
        as_ofs.add(page["as_of"])
        collected += [r["id"] for r in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert collected == [r["id"] for r in whole["items"]]
    assert len(set(collected)) == len(ids)
    assert len(as_ofs) == 1  # every page of one walk shares the first page's as_of


@pytest.mark.parametrize(("sort", "order"), SORTS)
def test_a_new_posting_between_pages_moves_no_row(api: Api, sort: str, order: str) -> None:
    _fill(api)
    baseline = [r["id"] for r in _page(api, sort=sort, order=order, limit=100)["items"]]
    first = _page(api, sort=sort, order=order, limit=5)
    company = api.seed.company("Aaa First")
    newest = api.seed.posting(company, board_id=api.seed.board(company), first_seen_at=now())
    api.seed.facts(newest, "backend", "entry", 1)
    collected = [r["id"] for r in first["items"]]
    cursor = first["next_cursor"]
    while cursor is not None:
        page = _page(api, sort=sort, order=order, limit=5, cursor=cursor)
        assert page["as_of"] == first["as_of"]
        collected += [r["id"] for r in page["items"]]
        cursor = page["next_cursor"]
    assert len(collected) == len(set(collected))
    assert [i for i in collected if i != newest] == baseline


def test_a_fresh_list_without_a_cursor_sees_the_new_posting(api: Api) -> None:
    _fill(api)
    first = _page(api, limit=5)
    company = api.seed.company("Zed")
    newest = api.seed.posting(company, board_id=api.seed.board(company))
    api.seed.facts(newest, "backend", "entry", 1)
    later = _page(api, limit=100)
    assert newest in [r["id"] for r in later["items"]]
    assert later["as_of"] >= first["as_of"]


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


@pytest.mark.parametrize(
    "cursor",
    [
        "!!!not-base64!!!",
        _encode(b"not json"),
        _encode(json.dumps([1, 2, 3]).encode()),
        _encode(json.dumps({}).encode()),
        _encode(json.dumps({"sort": 5, "id": "x", "as_of": "never"}).encode()),
        _encode(json.dumps("a string").encode()),
        _encode(b"\xff\xfe\x00"),
        "A" * 5000,
    ],
)
def test_a_malformed_cursor_gives_400(api: Api, cursor: str) -> None:
    _fill(api)
    response = api.client.get("/api/v1/jobs", params={"tab": "all", "cursor": cursor})
    assert response.status_code == 400


def test_a_damaged_real_cursor_never_gives_a_server_error(api: Api) -> None:
    _fill(api)
    cursor = _page(api, limit=3)["next_cursor"]
    assert cursor is not None
    for damaged in (cursor[:-3], cursor[:5], cursor[::-1], cursor.replace("e", "!", 1), cursor * 2):
        response = api.client.get("/api/v1/jobs", params={"tab": "all", "cursor": damaged})
        assert response.status_code in (200, 400), damaged


def test_companies_list_pages_the_same_way(api: Api) -> None:
    names = [f"Co {chr(97 + n)}" for n in range(9)] + ["co a2", "CO B2"]
    for name in names:
        api.seed.company(name)
    collected: list[str] = []
    cursor = None
    while True:
        extra: dict[str, str] = {} if cursor is None else {"cursor": cursor}
        page = api.get("/companies", limit=3, **extra)
        collected += [r["name"] for r in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert sorted(collected) == sorted(names)
    assert collected == sorted(names, key=lambda n: n.lower())
    assert api.client.get("/api/v1/companies", params={"cursor": "%%%"}).status_code == 400


def test_a_cursor_reused_with_another_sort_or_order_gives_400(api: Api) -> None:
    _fill(api)
    cursor = _page(api, sort="score", order="desc", limit=3)["next_cursor"]
    assert cursor is not None
    for other in ({"sort": "date", "order": "desc"}, {"sort": "score", "order": "asc"}):
        response = api.client.get("/api/v1/jobs", params={"tab": "all", "cursor": cursor, **other})
        assert response.status_code == 400
    again = api.client.get(
        "/api/v1/jobs", params={"tab": "all", "sort": "score", "order": "desc", "cursor": cursor}
    )
    assert again.status_code == 200


def test_a_cursor_may_be_continued_under_other_filters_and_limit(api: Api) -> None:
    _fill(api)
    cursor = _page(api, limit=3)["next_cursor"]
    response = api.client.get(
        "/api/v1/jobs", params={"tab": "all", "limit": 7, "verdict": "fit", "cursor": cursor}
    )
    assert response.status_code == 200


def test_a_cursor_with_a_naive_as_of_gives_400(api: Api) -> None:
    _fill(api)
    raw = {"sort": "score", "order": "desc", "key": "1.00", "id": 1, "as_of": "2026-12-11T12:00:00"}
    cursor = _encode(json.dumps(raw).encode())
    assert (
        api.client.get("/api/v1/jobs", params={"tab": "all", "cursor": cursor}).status_code == 400
    )
