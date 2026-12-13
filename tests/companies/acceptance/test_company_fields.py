"""Website and sector from real-shaped company files, and the category list."""

import json
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from job_radar.companies.api import TechmapCompany, TechmapRepo, parse_company_file
from tests.companies.acceptance.support import Env, Upstream, at, number

CATEGORIES = {"1": "AI/ML", "2": "Cyber Security", "3": "FinTech"}
A, B, C, D = (number(i) for i in (1, 2, 3, 4))


def real_file(name: str = "Acme Robotics", **overrides: Any) -> dict[str, Any]:
    """An invented company with the complete set of keys the real files carry."""
    body: dict[str, Any] = {
        "name": name,
        "description": "Invented robots.",
        "categoryId": 1,
        "size": "m",
        "logoFile": "acme.png",
        "websiteUrl": "https://www.Acme-Robotics.example.com/about",
        "careersUrl": "https://acme-robotics.example.com/careers",
        "linkedinId": "acme-robotics",
        "linkedinNum": 42,
        "crunchbaseId": "acme-robotics",
        "ivcId": "12345",
        "finderId": "acme",
        "xId": "acmerobotics",
        "facebookId": "acmerobotics",
        "breezyId": None,
        "comeetId": None,
        "greenhouseId": None,
        "leverId": None,
        "addresses": ["1 Invented St, Tel Aviv"],
        "isMultinational": False,
        "isActive": True,
    }
    return body | overrides


def parse(body: dict[str, Any], categories: Mapping[str, str] = CATEGORIES) -> TechmapCompany:
    return parse_company_file(A, json.dumps(body).encode(), categories)


def put_categories(upstream: Upstream, categories: Mapping[str, str] = CATEGORIES) -> None:
    upstream.put_raw("categories.json", json.dumps(categories).encode())


def warnings_with(caplog: pytest.LogCaptureFixture, needle: str) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING and needle in r.getMessage()
    ]


# ---------------------------------------------------------------- parsing


def test_real_keys_give_domain_and_sector() -> None:
    parsed = parse(real_file(categoryId=2))

    assert parsed.domain == "acme-robotics.example.com"
    assert parsed.category == "Cyber Security"
    assert parsed.name == "Acme Robotics"
    assert parsed.careers_url == "https://acme-robotics.example.com/careers"


def test_old_key_names_are_not_read() -> None:
    parsed = parse({"name": "Acme", "website": "https://acme.example.com", "category": "AI/ML"})

    assert parsed.domain is None
    assert parsed.category is None


def test_empty_website_gives_no_domain() -> None:
    assert parse(real_file(websiteUrl="")).domain is None


@pytest.mark.parametrize("category_id", [999, "1", 1.5, True, None, [1], {"id": 1}])
def test_unusable_category_id_gives_no_sector(category_id: Any) -> None:
    assert parse(real_file(categoryId=category_id)).category is None


def test_missing_category_id_gives_no_sector() -> None:
    body = real_file()
    del body["categoryId"]

    assert parse(body).category is None


# ---------------------------------------------------------------- the category list


def make_repo(tmp_path: Path, content: bytes | None) -> TechmapRepo:
    clone = tmp_path / "clone"
    clone.mkdir()
    if content is not None:
        (clone / "categories.json").write_bytes(content)
    return TechmapRepo((tmp_path / "upstream").as_uri(), clone)


def test_categories_are_read_from_the_clone(tmp_path: Path) -> None:
    repo = make_repo(tmp_path, json.dumps(CATEGORIES).encode())

    assert dict(repo.categories()) == CATEGORIES


@pytest.mark.parametrize(
    "content",
    [None, b"{not json", b"", b"\xff\xfe\x00", b'["AI/ML"]'],
    ids=["missing", "syntax", "empty", "encoding", "not-an-object"],
)
def test_unusable_category_list_is_empty_with_one_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, content: bytes | None
) -> None:
    repo = make_repo(tmp_path, content)

    with caplog.at_level(logging.WARNING):
        result = repo.categories()

    assert dict(result) == {}
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


# ---------------------------------------------------------------- through a sync


@pytest.mark.integration
def test_sync_stores_domain_and_sector(env: Env, upstream: Upstream) -> None:
    put_categories(upstream)
    upstream.put(A, real_file(categoryId=3))
    upstream.commit()

    env.sync(at(0))

    row = env.company(A)
    assert row["domain"] == "acme-robotics.example.com"
    assert row["category"] == "FinTech"
    assert row["field_sources"]["domain"] == "techmap"
    assert row["field_sources"]["category"] == "techmap"


@pytest.mark.integration
def test_unknown_id_warns_once_for_each_distinct_id_in_every_run(
    env: Env, upstream: Upstream, caplog: pytest.LogCaptureFixture
) -> None:
    put_categories(upstream)
    for num, category_id in ((A, 7771), (B, 7771), (C, 7771), (D, 8882)):
        upstream.put(num, real_file(f"Company {num}", categoryId=category_id))
    upstream.commit()

    with caplog.at_level(logging.WARNING):
        env.sync(at(0))

    assert len(warnings_with(caplog, "7771")) == 1
    assert len(warnings_with(caplog, "8882")) == 1
    assert env.company(A)["category"] is None

    caplog.clear()
    upstream.put(A, real_file("Renamed", categoryId=7771))
    upstream.commit()
    with caplog.at_level(logging.WARNING):
        env.sync(at(1))

    assert len(warnings_with(caplog, "7771")) == 1


@pytest.mark.integration
@pytest.mark.parametrize("broken", [None, b"{not json"], ids=["missing", "broken"])
def test_sync_without_a_category_list_keeps_stored_sectors(
    env: Env, upstream: Upstream, caplog: pytest.LogCaptureFixture, broken: bytes | None
) -> None:
    put_categories(upstream)
    upstream.put(A, real_file())
    upstream.commit()
    env.sync(at(0))

    if broken is None:
        upstream.delete("categories.json")
    else:
        upstream.put_raw("categories.json", broken)
    upstream.put(A, real_file("Acme Renamed"))
    upstream.put(B, real_file("Newcomer"))
    upstream.commit()
    with caplog.at_level(logging.WARNING):
        summary = env.sync(at(1))

    assert (summary.changed, summary.created, summary.invalid) == (1, 1, 0)
    row = env.company(A)
    assert row["name"] == "Acme Renamed"
    assert row["category"] == "AI/ML"
    assert row["field_sources"]["category"] == "techmap"
    assert [c["field"] for c in env.changes(A)] == ["name"]
    assert env.company(B)["category"] is None
    assert env.company(B)["domain"] == "acme-robotics.example.com"
    assert len(warnings_with(caplog, "categories")) == 1
