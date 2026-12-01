import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from job_radar.feeds.models import Ats, FeedParseError, Posting
from job_radar.feeds.parsers import PARSERS

FIXTURES = Path(__file__).parent.parent / "fixtures" / "feeds"


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _parse(ats: Ats, name: str) -> list[Posting]:
    return list(PARSERS[ats].parse("examplelabs", _fixture(name)))


def _is_utc(value: datetime | None) -> bool:
    return value is not None and value.utcoffset() == timedelta(0)


def test_greenhouse_parses_fixture() -> None:
    postings = _parse(Ats.GREENHOUSE, "greenhouse_jobs.json")
    assert [p.external_id for p in postings] == ["1001", "1002", "1004"]
    first = postings[0]
    assert first.ats is Ats.GREENHOUSE
    assert first.board == "examplelabs"
    assert first.title == "Junior Backend Engineer"
    assert first.location == "Tel Aviv, Israel"
    assert first.url == "https://boards.example.com/examplelabs/jobs/1001"
    assert first.apply_url is None
    assert first.department == "Engineering"
    assert first.body_text == "Join Example Labs & build things.\nWrite Python\nReview code"
    assert first.published_at == datetime(2026, 7, 6, 16, 59, 11, tzinfo=UTC)
    assert postings[1].department is None


def test_greenhouse_published_at_is_utc_aware() -> None:
    postings = _parse(Ats.GREENHOUSE, "greenhouse_jobs.json")
    assert all(_is_utc(p.published_at) for p in postings)


def test_greenhouse_skips_job_without_id_and_logs(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        postings = _parse(Ats.GREENHOUSE, "greenhouse_jobs.json")
    assert "Job With No Id" not in [p.title for p in postings]
    assert len(postings) == 3
    assert sum("skipped" in r.getMessage() for r in caplog.records) == 1


@pytest.mark.parametrize("payload", [b'{"items": []}', b'{"jobs": {}}', b"[]", b"not json"])
def test_greenhouse_wrong_shape_raises(payload: bytes) -> None:
    with pytest.raises(FeedParseError):
        PARSERS[Ats.GREENHOUSE].parse("examplelabs", payload)


def test_comeet_parses_fixture() -> None:
    postings = _parse(Ats.COMEET, "comeet_positions.json")
    assert [p.external_id for p in postings] == ["EX.001", "EX.002", "EX.004"]
    first = postings[0]
    assert first.ats is Ats.COMEET
    assert first.title == "Junior Software Engineer"
    assert first.location == "Israel, Tel Aviv, IL"
    assert first.url.endswith("/EX.001")
    assert first.apply_url == "https://examplelabs.example/open-positions/EX.001"
    assert first.department == "Software Engineering"
    assert first.body_text == (
        "Description\nWe build example software & tools.\n\nRequirements\nPython\nSQL"
    )
    assert postings[1].apply_url is None
    assert postings[1].location == "Poland, PL"
    assert postings[2].location == "Herzliya, IL, Israel"
    assert postings[2].department is None


def test_comeet_published_at_is_always_none() -> None:
    postings = _parse(Ats.COMEET, "comeet_positions.json")
    assert all(p.published_at is None for p in postings)


def test_comeet_skips_job_without_uid_and_logs(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        postings = _parse(Ats.COMEET, "comeet_positions.json")
    assert "Position With No Uid" not in [p.title for p in postings]
    assert sum("skipped" in r.getMessage() for r in caplog.records) == 1


@pytest.mark.parametrize("payload", [b'{"jobs": []}', b"null", b"not json"])
def test_comeet_wrong_shape_raises(payload: bytes) -> None:
    with pytest.raises(FeedParseError):
        PARSERS[Ats.COMEET].parse("examplelabs", payload)


def test_lever_parses_fixture() -> None:
    postings = _parse(Ats.LEVER, "lever_postings.json")
    assert [p.external_id[-1] for p in postings] == ["1", "2", "4"]
    first = postings[0]
    assert first.ats is Ats.LEVER
    assert first.title == "Junior Platform Engineer"
    assert first.location == "Tel Aviv, Israel"
    assert first.url.startswith("https://jobs.example.com/examplelabs/")
    assert first.apply_url is not None
    assert first.apply_url.endswith("/apply")
    assert first.department == "Engineering"
    assert first.body_text == (
        "Build example services.\n\nWhat you will do:\nWrite code\nFix bugs\n\n"
        "What we need:\nCuriosity"
    )
    assert first.published_at == datetime.fromtimestamp(1790000000, UTC)
    assert postings[2].department is None


def test_lever_published_at_is_utc_aware() -> None:
    postings = _parse(Ats.LEVER, "lever_postings.json")
    assert all(_is_utc(p.published_at) for p in postings)


def test_lever_skips_posting_without_id_and_logs(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        postings = _parse(Ats.LEVER, "lever_postings.json")
    assert "Posting With No Id" not in [p.title for p in postings]
    assert sum("skipped" in r.getMessage() for r in caplog.records) == 1


@pytest.mark.parametrize("payload", [b'{"jobs": []}', b'"x"', b"not json"])
def test_lever_wrong_shape_raises(payload: bytes) -> None:
    with pytest.raises(FeedParseError):
        PARSERS[Ats.LEVER].parse("examplelabs", payload)


@pytest.mark.parametrize(
    ("ats", "name"),
    [
        (Ats.GREENHOUSE, "greenhouse_jobs.json"),
        (Ats.COMEET, "comeet_positions.json"),
        (Ats.LEVER, "lever_postings.json"),
    ],
)
def test_parse_returns_an_iterator_not_a_list(ats: Ats, name: str) -> None:
    result = PARSERS[ats].parse("examplelabs", _fixture(name))
    assert not isinstance(result, list)
    assert iter(result) is result


def test_bad_job_entries_do_not_stop_the_rest() -> None:
    payload: Any = {"jobs": [None, 5, {"id": 1, "title": "Kept"}, {"id": 2}]}
    postings = list(PARSERS[Ats.GREENHOUSE].parse("b", json.dumps(payload).encode()))
    assert [p.title for p in postings] == ["Kept"]
    assert postings[0].location == ""
    assert postings[0].body_text == ""
