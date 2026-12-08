"""Acceptance criterion 7: a 304 repeats the last fetch."""

import pytest

from job_radar.db.api import BoardStatus, RunStatus
from job_radar.feeds.api import Ats
from tests.postings.acceptance.support import (
    ALL_ATS,
    NOT_MODIFIED,
    Env,
    at,
    fixture_body,
    ok,
    parse,
    without,
)

pytestmark = pytest.mark.integration

ETAG_1 = 'W/"first"'
ETAG_2 = 'W/"second"'


@pytest.mark.parametrize("ats", ALL_ATS)
def test_ac7_304_keeps_seen_rows_open_and_closes_the_one_already_missing(
    env: Env, ats: Ats
) -> None:
    board_id = env.new_board(ats)
    full = fixture_body(ats, clean=True)
    postings = parse(ats, full)
    target = postings[0].external_id
    others = [p.external_id for p in postings[1:]]
    env.poll(board_id, ok(full, ETAG_1), at(0))
    env.poll(board_id, ok(without(ats, target), ETAG_2), at(1))
    assert env.sources()[target]["missed_runs"] == 1
    raw_before = env.raw_keys(ats)
    announced = env.events("posting.discovered")

    summary = env.poll(board_id, NOT_MODIFIED, at(2))

    assert summary.status == RunStatus.NOT_MODIFIED
    assert (summary.new, summary.changed, summary.closed) == (0, 0, 1)
    assert summary.raw_key is None
    assert summary.discovered == ()
    assert env.raw_keys(ats) == raw_before
    run = env.runs()[2]
    assert run["status"] == "not_modified"
    assert run["http_status"] == 304
    assert run["raw_key"] is None
    assert run["items_closed"] == 1
    assert env.board(board_id)["etag"] == ETAG_2
    assert env.board(board_id)["last_polled_at"] == at(2)
    # The row that was already missing is closed (source and golden).
    assert env.sources()[target]["closed_at"] == at(2)
    assert env.golden_of(target)["closed_at"] == at(2)
    # Rows that were seen in the last fetch count as seen now.
    for other in others:
        row = env.sources()[other]
        assert row["closed_at"] is None
        assert row["missed_runs"] == 0
        assert row["last_seen_at"] == at(2)
        assert env.golden_of(other)["last_seen_at"] == at(2)
    assert env.events("posting.discovered") == announced


def test_ac7_many_304s_in_a_row_never_close_rows_that_were_in_the_last_fetch(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    env.poll(board_id, ok(fixture_body(Ats.GREENHOUSE, clean=True), ETAG_1), at(0))

    for hour in range(1, 6):
        env.poll(board_id, NOT_MODIFIED, at(hour))

    for row in env.sources().values():
        assert row["closed_at"] is None
        assert row["missed_runs"] == 0
        assert row["last_seen_at"] == at(5)
    assert env.board(board_id)["etag"] == ETAG_1
    assert env.count("core.posting_source_row") == len(env.sources())
    assert len(env.raw_keys(Ats.GREENHOUSE)) == 1


def test_ac7_a_row_missing_from_the_last_fetch_closes_after_two_304s(env: Env) -> None:
    ats = Ats.GREENHOUSE
    board_id = env.new_board(ats)
    full = fixture_body(ats, clean=True)
    target = parse(ats, full)[0].external_id
    env.poll(board_id, ok(full), at(0))
    env.poll(board_id, ok(without(ats, target)), at(1))  # missed_runs = 1

    env.poll(board_id, NOT_MODIFIED, at(2))  # the same fetch again: missing again, so closed

    assert env.sources()[target]["closed_at"] == at(2)
    env.poll(board_id, NOT_MODIFIED, at(3))
    # Closed rows stay closed and are not marked as seen.
    assert env.sources()[target]["closed_at"] == at(2)
    assert env.sources()[target]["last_seen_at"] == at(0)


def test_ac7_a_304_on_a_board_without_rows_is_a_valid_run(env: Env) -> None:
    board_id = env.new_board(Ats.LEVER)

    summary = env.poll(board_id, NOT_MODIFIED, at(0))

    assert summary.status == RunStatus.NOT_MODIFIED
    assert (summary.new, summary.changed, summary.closed) == (0, 0, 0)
    assert env.board(board_id)["last_polled_at"] == at(0)


def test_ac7_a_304_clears_failures_and_brings_an_unhealthy_board_back(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, status=BoardStatus.UNHEALTHY, failures=3)

    env.poll(board_id, NOT_MODIFIED, at(0))

    board = env.board(board_id)
    assert board["status"] == "ok"
    assert board["consecutive_failures"] == 0
    assert board["last_polled_at"] == at(0)
