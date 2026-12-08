"""Acceptance criteria 8 to 11: blocked, failed and raw-store behaviour."""

import logging
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

import pytest
from sqlalchemy.orm import Session

from job_radar.db.api import BoardStatus, RunStatus
from job_radar.feeds.api import Ats
from job_radar.postings.api import PollResponse, record_poll
from tests.postings.acceptance.support import (
    ALL_ATS,
    NOW,
    Env,
    at,
    fixture_body,
    ok,
    parse,
    raw_path,
    without,
)

pytestmark = pytest.mark.integration

ETAG_OLD = 'W/"old"'


def _board_with_one_missed_run(env: Env, status: BoardStatus = BoardStatus.OK) -> tuple[int, str]:
    """A board with postings, one of which has already missed one run (so a reset would show)."""
    ats = Ats.GREENHOUSE
    board_id = env.new_board(ats)
    full = fixture_body(ats, clean=True)
    target = parse(ats, full)[0].external_id
    env.poll(board_id, ok(full, ETAG_OLD), at(0))
    env.poll(board_id, ok(without(ats, target), ETAG_OLD), at(1))
    assert env.sources()[target]["missed_runs"] == 1
    env.update_board(board_id, status=status.value)
    return board_id, target


# ------------------------------------------------------------------ criterion 8


@pytest.mark.parametrize("code", [403, 429])
@pytest.mark.parametrize("start", [BoardStatus.OK, BoardStatus.UNHEALTHY])
@pytest.mark.parametrize("body", [None, b"<html>Too many requests</html>"])
def test_ac8_blocked_pauses_the_board_and_touches_no_posting(
    env: Env, code: int, start: BoardStatus, body: bytes | None
) -> None:
    board_id, _ = _board_with_one_missed_run(env, start)
    snapshot = env.snapshot()
    raw_before = env.raw_keys(Ats.GREENHOUSE)

    summary = env.poll(board_id, PollResponse(code, body=body, etag="not-saved"), at(2))

    assert summary.status == RunStatus.BLOCKED
    assert (summary.new, summary.changed, summary.closed) == (0, 0, 0)
    assert summary.raw_key is None
    assert summary.discovered == ()
    board = env.board(board_id)
    assert board["status"] == "paused"
    assert board["last_polled_at"] == at(2)
    assert board["etag"] == ETAG_OLD
    assert env.snapshot() == snapshot
    assert env.raw_keys(Ats.GREENHOUSE) == raw_before
    run = env.runs()[2]
    assert run["status"] == "blocked"
    assert run["http_status"] == code
    assert run["raw_key"] is None


# ------------------------------------------------------------------ criterion 9

# (response, expected error text; None means "some non-empty text")
FAILURES: list[tuple[PollResponse, str | None]] = [
    (PollResponse(500, body=b"Internal Server Error"), "HTTP 500"),
    (PollResponse(404), "HTTP 404"),
    (PollResponse(503, error="upstream said no"), "upstream said no"),
    (PollResponse(None, error="connection timed out"), "connection timed out"),
    (PollResponse(None), None),
    (PollResponse(200, body=b"<html>not json</html>", etag="from-bad-body"), None),
    (PollResponse(200, body=b'{"jobs": "not a list"}', etag="from-bad-body"), None),
    (PollResponse(200, body=None), None),
]
FAILURE_IDS = [
    "500",
    "404",
    "503-with-text",
    "timeout",
    "no-answer",
    "bad-json",
    "bad-shape",
    "no-body",
]


@pytest.mark.parametrize(("response", "error"), FAILURES, ids=FAILURE_IDS)
def test_ac9_failure_counts_up_marks_unhealthy_and_recovers_without_touching_postings(
    env: Env, response: PollResponse, error: str | None
) -> None:
    board_id, target = _board_with_one_missed_run(env)
    snapshot = env.snapshot()

    first = env.poll(board_id, response, at(2))

    assert first.status == RunStatus.FAILED
    assert (first.new, first.changed, first.closed) == (0, 0, 0)
    assert first.discovered == ()
    board = env.board(board_id)
    assert board["consecutive_failures"] == 1
    assert board["status"] == "ok"
    assert board["last_polled_at"] == at(2)
    assert board["etag"] == ETAG_OLD
    run = env.runs()[2]
    assert run["status"] == "failed"
    assert run["http_status"] == response.http_status
    assert run["requests"] == 1
    assert run["items_new"] == run["items_changed"] == run["items_closed"] == 0
    if error is None:
        assert isinstance(run["error"], str)
        assert run["error"]
    else:
        assert run["error"] == error
    assert env.snapshot() == snapshot  # no posting row changed, missed_runs not reset or raised

    env.poll(board_id, response, at(3))

    board = env.board(board_id)
    assert board["consecutive_failures"] == 2
    assert board["status"] == "unhealthy"
    assert env.snapshot() == snapshot

    env.poll(board_id, response, at(4))
    assert env.board(board_id)["consecutive_failures"] == 3
    assert env.board(board_id)["status"] == "unhealthy"
    assert env.snapshot() == snapshot

    # A good poll resets the counter and the status. The posting that was missing from the
    # last good fetch is still missing, so only now does its second miss happen.
    recovered = env.poll(board_id, ok(without(Ats.GREENHOUSE, target)), at(5))

    assert recovered.status == RunStatus.OK
    board = env.board(board_id)
    assert board["consecutive_failures"] == 0
    assert board["status"] == "ok"
    assert recovered.closed == 1
    assert env.sources()[target]["closed_at"] == at(5)


@pytest.mark.parametrize("status", [BoardStatus.PAUSED, BoardStatus.OFF])
def test_ac9_failures_do_not_change_a_paused_or_off_board(env: Env, status: BoardStatus) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, status=status)

    for hour in range(3):
        env.poll(board_id, PollResponse(500), at(hour))

    board = env.board(board_id)
    assert board["status"] == status.value
    assert board["consecutive_failures"] == 3


def test_ac9_the_unhealthy_flag_needs_failures_in_a_row(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    body = fixture_body(Ats.GREENHOUSE, clean=True)

    env.poll(board_id, PollResponse(500), at(0))
    env.poll(board_id, ok(body), at(1))
    env.poll(board_id, PollResponse(500), at(2))

    board = env.board(board_id)
    assert board["consecutive_failures"] == 1
    assert board["status"] == "ok"


# ------------------------------------------------------------------ criterion 10

BAD_BODIES = [
    (Ats.GREENHOUSE, b"<html>Service unavailable</html>"),
    (Ats.GREENHOUSE, b'{"jobs": "not a list"}'),
    (Ats.GREENHOUSE, b"[]"),
    (Ats.COMEET, b'{"positions": []}'),
    (Ats.LEVER, b'{"jobs": []}'),
    (Ats.LEVER, b"\xff\xfe\x00 not utf-8"),
]


@pytest.mark.parametrize(("ats", "body"), BAD_BODIES)
def test_ac10_an_unparsable_body_is_kept_and_its_key_logged(
    env: Env, ats: Ats, body: bytes
) -> None:
    board_id = env.new_board(ats)

    summary = env.poll(board_id, ok(body), NOW)

    assert summary.status == RunStatus.FAILED
    assert summary.raw_key is not None
    assert env.raw_keys(ats) == [summary.raw_key]
    assert env.store.get(summary.raw_key) == body
    assert env.runs()[0]["raw_key"] == summary.raw_key
    assert env.runs()[0]["status"] == "failed"
    assert env.count("core.posting_source_row") == 0
    assert env.count("core.posting") == 0


@pytest.mark.parametrize("ats", ALL_ATS)
def test_ac10_an_ok_body_is_stored_byte_for_byte_under_the_documented_key(
    env: Env, ats: Ats
) -> None:
    board_id = env.new_board(ats)
    body = fixture_body(ats)

    summary = env.poll(board_id, ok(body), NOW)

    assert summary.raw_key == raw_path(ats, board_id, NOW)
    assert env.store.get(summary.raw_key) == body
    assert env.runs()[0]["raw_key"] == summary.raw_key


def test_ac10_the_raw_body_is_stored_in_the_utc_day_of_the_fetch(env: Env) -> None:
    now = datetime(2026, 12, 8, 1, 30, 0, tzinfo=timezone(timedelta(hours=2)))  # 7 Dec in UTC
    board_id = env.new_board(Ats.LEVER)

    summary = env.poll(board_id, ok(fixture_body(Ats.LEVER)), now)

    assert summary.raw_key is not None
    assert summary.raw_key.startswith("raw/lever/2026-12-07/")
    assert list(env.store.iter_keys("lever", date(2026, 12, 7), date(2026, 12, 7))) == [
        summary.raw_key
    ]
    assert now.astimezone(UTC).date() == date(2026, 12, 7)


# ------------------------------------------------------------------ criterion 11


class _BrokenStore:
    """A raw store whose ``put`` always raises."""

    def __init__(self, error: Exception) -> None:
        self._error = error
        self.calls = 0

    def put(self, source_key: str, name: str, body: bytes, fetched_at: datetime) -> str:
        self.calls += 1
        raise self._error

    def get(self, key: str) -> bytes:
        raise NotImplementedError

    def iter_keys(self, source_key: str, start: date, end: date) -> Any:
        raise NotImplementedError


@pytest.mark.parametrize("error", [OSError("disk full"), RuntimeError("s3 is down")])
def test_ac11_a_raw_store_that_raises_does_not_lose_the_poll(
    env: Env, error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    body = fixture_body(Ats.GREENHOUSE, clean=True)
    store = _BrokenStore(error)

    with Session(env.db.core) as session, caplog.at_level(logging.WARNING):
        summary = record_poll(session, store, board_id, ok(body), NOW)
        session.commit()

    assert store.calls == 1
    assert summary.status == RunStatus.OK
    assert summary.raw_key is None
    assert summary.new == len(parse(Ats.GREENHOUSE, body))
    assert env.count("core.posting_source_row") == summary.new
    assert env.count("core.posting") == summary.new
    run = env.runs()[0]
    assert run["status"] == "ok"
    assert run["raw_key"] is None
    assert run["items_new"] == summary.new
    assert any(record.levelno >= logging.WARNING for record in caplog.records)
    assert env.board(board_id)["last_polled_at"] == NOW


def test_ac11_a_broken_raw_store_does_not_hide_a_parse_failure(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    with Session(env.db.core) as session:
        summary = record_poll(
            session, _BrokenStore(OSError("disk full")), board_id, ok(b"<html>"), NOW
        )
        session.commit()

    assert summary.status == RunStatus.FAILED
    assert summary.raw_key is None
    assert env.runs()[0]["status"] == "failed"
    assert env.board(board_id)["consecutive_failures"] == 1


def test_raw_store_is_not_used_for_answers_without_a_body(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)

    for response in (PollResponse(500, body=b"error page"), PollResponse(None), PollResponse(403)):
        env.poll(board_id, response, at(0))

    assert env.raw_keys(Ats.GREENHOUSE) == []
