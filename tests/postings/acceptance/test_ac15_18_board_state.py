"""Acceptance criteria 15, 17 and 18: stale tier, ETag and board status."""

from datetime import timedelta

import pytest

from job_radar.db.api import BoardStatus, BoardTier
from job_radar.feeds.api import Ats
from job_radar.postings.api import PollResponse
from tests.postings.acceptance.support import (
    NOT_MODIFIED,
    NOW,
    Env,
    at,
    empty_body,
    fixture_body,
    ok,
)

pytestmark = pytest.mark.integration

EMPTY = empty_body(Ats.GREENHOUSE)


# ------------------------------------------------------------------ criterion 15


@pytest.mark.parametrize("response", [ok(EMPTY), NOT_MODIFIED], ids=["200", "304"])
@pytest.mark.parametrize(("days", "tier"), [(91, "stale"), (89, "normal")])
def test_ac15_a_board_whose_newest_posting_is_old_goes_stale(
    env: Env, response: PollResponse, days: int, tier: str
) -> None:
    newest = NOW - timedelta(days=days)
    board_id = env.new_board(Ats.GREENHOUSE, newest_posting_at=newest)

    env.poll(board_id, response, NOW)

    board = env.board(board_id)
    assert board["tier"] == tier
    assert board["newest_posting_at"] == newest  # a run without new rows leaves it alone


def test_ac15_a_new_posting_brings_a_stale_board_back_to_normal(env: Env) -> None:
    board_id = env.new_board(
        Ats.GREENHOUSE,
        tier=BoardTier.STALE,
        newest_posting_at=NOW - timedelta(days=200),
    )

    env.poll(board_id, ok(fixture_body(Ats.GREENHOUSE)), NOW)

    board = env.board(board_id)
    assert board["tier"] == "normal"
    assert board["newest_posting_at"] == NOW


def test_ac15_a_stale_board_without_new_postings_stays_stale(env: Env) -> None:
    board_id = env.new_board(
        Ats.GREENHOUSE,
        tier=BoardTier.STALE,
        newest_posting_at=NOW - timedelta(days=200),
    )

    env.poll(board_id, ok(EMPTY), NOW)

    assert env.board(board_id)["tier"] == "stale"


def test_ac15_a_reopened_posting_is_not_a_new_posting(env: Env) -> None:
    ats = Ats.GREENHOUSE
    board_id = env.new_board(ats)
    body = fixture_body(ats, clean=True)
    first = NOW - timedelta(days=120)
    env.poll(board_id, ok(body), first)
    env.poll(board_id, ok(EMPTY), first + timedelta(hours=1))
    env.poll(board_id, ok(EMPTY), first + timedelta(hours=2))  # everything closed

    env.poll(board_id, ok(body), NOW)  # the same jobs come back: not new

    board = env.board(board_id)
    assert board["newest_posting_at"] == first
    assert board["tier"] == "stale"


@pytest.mark.parametrize(("days", "tier"), [(91, "stale"), (89, "normal")])
def test_ac15_without_newest_posting_the_first_ok_run_is_the_yardstick(
    env: Env, days: int, tier: str
) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    first = NOW - timedelta(days=days)
    env.poll(board_id, ok(EMPTY), first)
    assert env.board(board_id)["newest_posting_at"] is None
    assert env.board(board_id)["tier"] == "normal"  # its own first run is not old

    env.poll(board_id, ok(EMPTY), NOW)

    assert env.board(board_id)["tier"] == tier


def test_ac15_runs_that_were_not_ok_do_not_start_the_clock(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    env.poll(board_id, PollResponse(500), NOW - timedelta(days=120))
    env.poll(board_id, NOT_MODIFIED, NOW - timedelta(days=119))

    env.poll(board_id, ok(EMPTY), NOW)

    assert env.board(board_id)["tier"] == "normal"


@pytest.mark.parametrize("response", [PollResponse(500), PollResponse(403), PollResponse(None)])
def test_ac15_failed_and_blocked_runs_never_change_the_tier(
    env: Env, response: PollResponse
) -> None:
    board_id = env.new_board(
        Ats.GREENHOUSE, newest_posting_at=NOW - timedelta(days=300), tier=BoardTier.NORMAL
    )

    env.poll(board_id, response, NOW)

    assert env.board(board_id)["tier"] == "normal"


def test_ac15_a_fast_board_with_new_postings_stays_fast(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, tier=BoardTier.FAST)

    env.poll(board_id, ok(fixture_body(Ats.GREENHOUSE)), NOW)

    assert env.board(board_id)["tier"] == "fast"


# ------------------------------------------------------------------ criterion 17


def test_ac17_the_etag_of_a_200_is_saved_and_a_missing_one_clears_it(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    body = fixture_body(Ats.GREENHOUSE, clean=True)

    env.poll(board_id, ok(body, 'W/"abc-123"'), at(0))
    assert env.board(board_id)["etag"] == 'W/"abc-123"'

    env.poll(board_id, ok(body, '"strong-tag"'), at(1))
    assert env.board(board_id)["etag"] == '"strong-tag"'

    env.poll(board_id, ok(body, None), at(2))
    assert env.board(board_id)["etag"] is None


def test_ac17_etags_belong_to_their_own_board(env: Env) -> None:
    board_a = env.new_board(Ats.GREENHOUSE, "board-a")
    board_b = env.new_board(Ats.LEVER, "board-b")

    env.poll(board_a, ok(EMPTY, "tag-a"), at(0))
    env.poll(board_b, ok(b"[]", "tag-b"), at(0))

    assert env.board(board_a)["etag"] == "tag-a"
    assert env.board(board_b)["etag"] == "tag-b"


def test_ac17_a_304_with_an_etag_in_the_response_keeps_the_saved_one(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    env.poll(board_id, ok(EMPTY, "saved"), at(0))

    env.poll(board_id, PollResponse(304, etag="other"), at(1))

    assert env.board(board_id)["etag"] == "saved"


# ------------------------------------------------------------------ criterion 18


@pytest.mark.parametrize(
    "status",
    [BoardStatus.PAUSED, BoardStatus.OFF, BoardStatus.PENDING_REVIEW, BoardStatus.STALE],
)
@pytest.mark.parametrize("response", [ok(EMPTY), NOT_MODIFIED], ids=["200", "304"])
def test_ac18_an_ok_run_leaves_these_statuses_alone(
    env: Env, status: BoardStatus, response: PollResponse
) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, status=status, failures=1)

    env.poll(board_id, response, NOW)

    board = env.board(board_id)
    assert board["status"] == status.value
    assert board["consecutive_failures"] == 0
    assert board["last_polled_at"] == NOW


def test_ac18_an_ok_run_on_a_healthy_board_keeps_it_ok(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE, status=BoardStatus.OK)

    env.poll(board_id, ok(EMPTY), NOW)

    assert env.board(board_id)["status"] == "ok"
    assert env.board(board_id)["last_polled_at"] == NOW
