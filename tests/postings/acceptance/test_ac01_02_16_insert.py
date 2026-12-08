# ruff: noqa: RUF001  # Hebrew letters are intended here
"""Acceptance criteria 1, 2 and 16: a first 200 inserts source rows and golden postings."""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from job_radar.db.api import RunStatus
from job_radar.feeds.api import Ats, is_in_israel
from tests.postings.acceptance.support import (
    ALL_ATS,
    CONTENT_FIELDS,
    NOW,
    Env,
    edited,
    fixture_body,
    jobs,
    load,
    ok,
    parse,
    set_location,
    set_title,
)

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("ats", ALL_ATS)
def test_ac1_ac2_one_source_row_and_one_golden_posting_per_job(env: Env, ats: Ats) -> None:
    board_id = env.new_board(ats)
    body = fixture_body(ats)
    expected = parse(ats, body)
    # The fixtures hold one entry without an id; it is not a job and must not be stored.
    assert 0 < len(expected) < len(jobs(ats, load(ats)))

    summary = env.poll(board_id, ok(body), NOW)

    assert summary.status == RunStatus.OK
    assert summary.new == len(expected)
    assert summary.changed == 0
    assert summary.closed == 0
    sources = env.sources()
    goldens = env.postings()
    assert set(sources) == {p.external_id for p in expected}
    assert len(goldens) == len(expected)
    company_id = env.board(board_id)["company_id"]
    for posting in expected:
        row = sources[posting.external_id]
        assert row["source_key"] == ats.value
        assert row["board_id"] == board_id
        golden = goldens[row["posting_id"]]
        for field in CONTENT_FIELDS:
            assert row[field] == getattr(posting, field), field
            assert golden[field] == getattr(posting, field), field
        assert golden["company_id"] == company_id
        assert golden["in_israel"] is is_in_israel(posting.location)
        assert golden["field_sources"] == dict.fromkeys(CONTENT_FIELDS, ats.value)
        for table_row in (row, golden):
            assert table_row["first_seen_at"] == NOW
            assert table_row["last_seen_at"] == NOW
            assert table_row["closed_at"] is None
        assert row["missed_runs"] == 0
    # Each source row has its own golden posting (1:1 for now).
    assert len({row["posting_id"] for row in sources.values()}) == len(expected)


@pytest.mark.parametrize("ats", ALL_ATS)
def test_payload_is_the_parsed_posting_as_json(env: Env, ats: Ats) -> None:
    board_id = env.new_board(ats)
    body = fixture_body(ats)
    env.poll(board_id, ok(body), NOW)

    sources = env.sources()
    for posting in parse(ats, body):
        payload = sources[posting.external_id]["payload"]
        assert isinstance(payload, dict)
        assert payload["external_id"] == posting.external_id
        assert payload["title"] == posting.title
        assert payload["location"] == posting.location
        assert payload["ats"] == ats.value
        if posting.published_at is None:
            assert payload["published_at"] is None
        else:
            assert isinstance(payload["published_at"], str)
            assert datetime.fromisoformat(payload["published_at"]) == posting.published_at


def test_hebrew_text_is_stored_exactly_and_counts_as_israel(env: Env) -> None:
    title = "מפתח/ת Backend זוטר/ה"
    location = "תל אביב, ישראל"
    assert is_in_israel(location)

    def change(items: list[dict[str, Any]]) -> None:
        set_title(Ats.LEVER, items[0], title)
        set_location(Ats.LEVER, items[0], location)
        items[0]["descriptionPlain"] = "אנחנו מחפשים מפתחים — תיאור המשרה\nשורה שנייה"

    body = edited(Ats.LEVER, change)
    board_id = env.new_board(Ats.LEVER)
    env.poll(board_id, ok(body), NOW)
    first = parse(Ats.LEVER, body)[0]

    row = env.sources()[first.external_id]
    assert row["title"] == title
    assert row["location"] == location
    assert row["body_text"] == first.body_text
    assert "אנחנו מחפשים" in row["body_text"]
    golden = env.golden_of(first.external_id)
    assert golden["title"] == title
    assert golden["in_israel"] is True
    # The same body again is not a change (Hebrew compares equal to itself).
    again = env.poll(board_id, ok(body), NOW + timedelta(hours=1))
    assert again.changed == 0
    assert again.new == 0


def test_a_very_long_body_text_is_stored_whole(env: Env) -> None:
    long_text = "word " * 80_000

    def change(items: list[dict[str, Any]]) -> None:
        items[0]["descriptionPlain"] = long_text

    body = edited(Ats.LEVER, change)
    board_id = env.new_board(Ats.LEVER)
    env.poll(board_id, ok(body), NOW)
    first = parse(Ats.LEVER, body)[0]

    assert len(first.body_text) >= len(long_text.strip())
    assert env.sources()[first.external_id]["body_text"] == first.body_text
    assert env.golden_of(first.external_id)["body_text"] == first.body_text


def test_every_timestamp_uses_the_given_now_whatever_its_timezone(env: Env) -> None:
    jerusalem = timezone(timedelta(hours=2))
    now = datetime(2026, 12, 8, 1, 30, 0, tzinfo=jerusalem)  # still 7 December in UTC
    board_id = env.new_board(Ats.GREENHOUSE)

    env.poll(board_id, ok(fixture_body(Ats.GREENHOUSE)), now)

    for row in env.sources().values():
        assert row["first_seen_at"] == now
        assert row["last_seen_at"] == now
    for golden in env.postings().values():
        assert golden["first_seen_at"] == now
    run = env.runs()[0]
    assert run["started_at"] == now
    assert run["finished_at"] == now
    assert env.board(board_id)["last_polled_at"] == now
    assert env.board(board_id)["newest_posting_at"] == now


@pytest.mark.parametrize("ats", ALL_ATS)
def test_ac16_duplicate_external_ids_in_one_body_give_one_row(
    env: Env, ats: Ats, caplog: pytest.LogCaptureFixture
) -> None:
    def add_duplicate(items: list[dict[str, Any]]) -> None:
        twin = dict(items[0])
        set_title(ats, twin, "DUPLICATE OF THE FIRST JOB")
        items.insert(1, twin)

    clean_body = edited(ats, lambda items: None)
    body = edited(ats, add_duplicate)
    unique = parse(ats, clean_body)
    assert len(parse(ats, body)) == len(unique) + 1
    board_id = env.new_board(ats)

    with caplog.at_level(logging.WARNING):
        summary = env.poll(board_id, ok(body), NOW)

    assert summary.new == len(unique)
    sources = env.sources()
    assert len(sources) == len(unique)
    assert env.count("core.posting") == len(unique)
    kept = sources[unique[0].external_id]
    assert kept["title"] == unique[0].title  # the first one wins
    assert "DUPLICATE" not in kept["title"]
    assert any(record.levelno >= logging.WARNING for record in caplog.records)
    assert env.runs()[0]["items_new"] == len(unique)


def test_a_board_with_no_jobs_yet_is_a_valid_first_poll(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)

    summary = env.poll(board_id, ok(b'{"jobs": []}'), NOW)

    assert summary.status == RunStatus.OK
    assert (summary.new, summary.changed, summary.closed) == (0, 0, 0)
    assert summary.discovered == ()
    assert env.row_counts()["core.posting_source_row"] == 0
    assert env.board(board_id)["last_polled_at"] == NOW
