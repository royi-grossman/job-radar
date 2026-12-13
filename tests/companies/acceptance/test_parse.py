"""Parsing one techmap company file."""

import dataclasses
import json
from typing import Any

import pytest

from job_radar.companies.api import (
    BoardRef,
    InvalidCompanyFile,
    TechmapCompany,
    parse_company_file,
)
from job_radar.feeds.api import Ats


def parse(data: Any, num: str = "000012345") -> TechmapCompany:
    raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
    return parse_company_file(num, raw, {"1": "Robotics"})


FULL = {
    "name": "Acme Robotics",
    "description": "Invented robots.",
    "categoryId": 1,
    "size": "m",
    "websiteUrl": "https://www.Acme-Robotics.example.com/about",
    "careersUrl": "https://acme-robotics.example.com/careers",
    "isActive": True,
    "comeetId": "acme/12.345",
    "greenhouseId": "acmerobotics",
    "leverId": "acme-robotics",
    "breezyId": "acme-breezy",
    "linkedinId": "acme-robotics",
    "linkedinNum": 42,
}


def test_every_used_field_is_mapped() -> None:
    parsed = parse(FULL)

    assert parsed.company_number == "000012345"
    assert parsed.name == "Acme Robotics"
    assert parsed.category == "Robotics"
    assert parsed.size == "m"
    assert parsed.domain == "acme-robotics.example.com"
    assert parsed.careers_url == "https://acme-robotics.example.com/careers"
    assert parsed.is_active is True


def test_the_payload_keeps_the_whole_object_including_unused_keys() -> None:
    assert dict(parse(FULL).payload) == FULL


def test_boards_come_from_comeet_greenhouse_and_lever_only() -> None:
    boards = {b.ats: b for b in parse(FULL).boards}

    assert set(boards) == {Ats.COMEET, Ats.GREENHOUSE, Ats.LEVER}
    assert len(parse(FULL).boards) == 3
    assert boards[Ats.GREENHOUSE].token == "acmerobotics"
    assert boards[Ats.LEVER].token == "acme-robotics"
    assert boards[Ats.COMEET].token == "acme/12.345"
    assert dict(boards[Ats.COMEET].extra) == {"slug": "acme", "uid": "12.345"}
    assert all(isinstance(b, BoardRef) for b in parse(FULL).boards)


def test_a_file_with_only_a_name_has_empty_optional_fields() -> None:
    parsed = parse({"name": "Acme"})

    assert parsed.category is None
    assert parsed.size is None
    assert parsed.domain is None
    assert parsed.careers_url is None
    assert parsed.is_active is None
    assert parsed.boards == ()


def test_the_number_is_taken_from_the_argument_with_leading_zeros() -> None:
    assert parse({"name": "Acme"}, "000000007").company_number == "000000007"


def test_hebrew_names_are_kept_as_written() -> None:
    assert parse({"name": 'אקמי רובוטיקה בע"מ'}).name == 'אקמי רובוטיקה בע"מ'


@pytest.mark.parametrize("size", ["xs", "s", "m", "l", "xl"])
def test_known_sizes_are_kept(size: str) -> None:
    assert parse({"name": "Acme", "size": size}).size == size


@pytest.mark.parametrize("size", ["huge", "", "xxl", None, 5, ["m"]])
def test_other_sizes_become_none(size: Any) -> None:
    assert parse({"name": "Acme", "size": size}).size is None


@pytest.mark.parametrize(
    ("website", "domain"),
    [
        ("https://www.Acme.example.com", "acme.example.com"),
        ("http://acme.example.com/path?x=1", "acme.example.com"),
        ("https://WWW.ACME.EXAMPLE.COM/", "acme.example.com"),
        ("https://sub.acme.example.com", "sub.acme.example.com"),
        ("https://acme.example.com:8443/x", "acme.example.com"),
        ("acme.example.com", "acme.example.com"),
        ("WWW.Acme.Example.com/jobs", "acme.example.com"),
        ("acme.example.com:8080", "acme.example.com"),
        ("not a url", None),
        ("", None),
        (None, None),
        (12, None),
    ],
)
def test_website_becomes_a_bare_lower_case_domain(website: Any, domain: str | None) -> None:
    assert parse({"name": "Acme", "websiteUrl": website}).domain == domain


@pytest.mark.parametrize("flag", [True, False])
def test_is_active_keeps_a_bool(flag: bool) -> None:
    assert parse({"name": "Acme", "isActive": flag}).is_active is flag


def test_is_active_null_is_none() -> None:
    assert parse({"name": "Acme", "isActive": None}).is_active is None


@pytest.mark.parametrize("comeet", ["acme", "", "/", "acme/", "/12.345", "a/b/c", None])
def test_malformed_comeet_ids_are_ignored_without_failing_the_file(comeet: Any) -> None:
    parsed = parse({"name": "Acme", "comeetId": comeet, "greenhouseId": "acmegh"})

    assert [b.ats for b in parsed.boards] == [Ats.GREENHOUSE]


@pytest.mark.parametrize("value", [123, True, ["acmegh"], {"id": "x"}])
def test_non_string_board_ids_are_ignored(value: Any) -> None:
    parsed = parse({"name": "Acme", "greenhouseId": value, "leverId": value, "comeetId": value})

    assert parsed.boards == ()


def test_board_tokens_keep_their_case_and_spelling() -> None:
    parsed = parse({"name": "Acme", "greenhouseId": "AcmeGH", "leverId": "Acme-LV"})

    assert {b.token for b in parsed.boards} == {"AcmeGH", "Acme-LV"}


@pytest.mark.parametrize("value", ["", None])
def test_empty_board_ids_make_no_board(value: Any) -> None:
    parsed = parse({"name": "Acme", "greenhouseId": value, "leverId": value})

    assert parsed.boards == ()


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"not json",
        b"[]",
        b'["name"]',
        b'"Acme"',
        b"null",
        b"{}",
        b'{"name": ""}',
        b'{"name": null}',
        b'{"name": 5}',
        b'{"description": "no name"}',
        b'\xff\xfe{"name": "Acme"}',
    ],
)
def test_files_without_a_usable_name_are_invalid(raw: bytes) -> None:
    with pytest.raises(InvalidCompanyFile):
        parse_company_file("000000001", raw, {})


def test_parsed_companies_are_immutable() -> None:
    parsed = parse({"name": "Acme"})

    with pytest.raises(dataclasses.FrozenInstanceError):
        parsed.name = "Other"  # type: ignore[misc]
