import json
import logging

import pytest

from job_radar.companies.models import InvalidCompanyFile
from job_radar.companies.parse import parse_company_file
from job_radar.feeds.api import Ats


def raw(**fields: object) -> bytes:
    return json.dumps({"name": "Acme Labs", **fields}).encode()


def test_all_fields_are_read() -> None:
    company = parse_company_file(
        "000123456",
        raw(
            category="Cyber",
            size="m",
            website="https://www.Acme-Labs.example.com/about",
            careersUrl="https://acme-labs.example.com/jobs",
            isActive=True,
            comeetId="acme/12.345",
            greenhouseId="acmelabs",
            leverId="acme-labs",
            breezyId="acme",
        ),
    )
    assert company.company_number == "000123456"
    assert (company.name, company.category, company.size) == ("Acme Labs", "Cyber", "m")
    assert company.domain == "acme-labs.example.com"
    assert company.careers_url == "https://acme-labs.example.com/jobs"
    assert company.is_active is True
    assert [(b.ats, b.token, dict(b.extra)) for b in company.boards] == [
        (Ats.COMEET, "acme/12.345", {"slug": "acme", "uid": "12.345"}),
        (Ats.GREENHOUSE, "acmelabs", {}),
        (Ats.LEVER, "acme-labs", {}),
    ]
    assert company.payload["breezyId"] == "acme"


def test_missing_optional_fields_are_none() -> None:
    company = parse_company_file("1", raw())
    assert (company.category, company.size, company.domain) == (None, None, None)
    assert (company.careers_url, company.is_active, company.boards) == (None, None, ())


@pytest.mark.parametrize("size", ["XXL", "", 3, None])
def test_unknown_size_is_none(size: object) -> None:
    assert parse_company_file("1", raw(size=size)).size is None


@pytest.mark.parametrize(
    ("website", "domain"),
    [
        ("acme.example.com", "acme.example.com"),
        ("HTTP://WWW.Acme.Example.com:8080/x?y=1", "acme.example.com"),
        ("not a url", None),
        ("localhost", None),
        ("http://[bad", None),
        ("", None),
        (42, None),
    ],
)
def test_website_becomes_host_only(website: object, domain: str | None) -> None:
    assert parse_company_file("1", raw(website=website)).domain == domain


def test_is_active_must_be_boolean() -> None:
    assert parse_company_file("1", raw(isActive="yes")).is_active is None
    assert parse_company_file("1", raw(isActive=False)).is_active is False


def test_malformed_comeet_id_is_ignored_with_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        company = parse_company_file("1", raw(comeetId="no-slash", greenhouseId="gh"))
    assert [b.ats for b in company.boards] == [Ats.GREENHOUSE]
    assert "comeetId" in caplog.text


def test_ids_are_kept_as_given_and_unusable_ones_are_ignored(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        company = parse_company_file(
            "1", raw(greenhouseId="AcmeGH", leverId=12, comeetId="", breezyId="x")
        )
    assert [(b.ats, b.token) for b in company.boards] == [(Ats.GREENHOUSE, "AcmeGH")]
    assert "leverId" in caplog.text and "comeetId" in caplog.text


@pytest.mark.parametrize(
    "body",
    [b"{", b"[]", b"\xff\xfe", b'{"name": ""}', b'{"name": 5}', b"{}"],
)
def test_unusable_files_are_invalid(body: bytes) -> None:
    with pytest.raises(InvalidCompanyFile):
        parse_company_file("1", body)
