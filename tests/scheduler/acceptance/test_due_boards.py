"""Which boards are due now, and how the dispatcher sends them."""

from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.db.api import BoardStatus, BoardTier
from job_radar.feeds.api import Ats
from job_radar.scheduler.api import (
    DispatchSummary,
    Queue,
    ScheduleSettings,
    dispatch_due_polls,
    due_boards,
)
from tests.poller.acceptance.support import Env
from tests.scheduler.acceptance.support import NOW, Sent, ago, board, clock_at, make_settings

S = make_settings()


def due(env: Env, s: ScheduleSettings = S) -> list[tuple[int, Ats]]:
    with Session(env.db.core) as session:
        return due_boards(session, NOW, s)


def dispatch(env: Env, s: ScheduleSettings = S) -> tuple[DispatchSummary, Sent]:
    sent = Sent()
    summary = dispatch_due_polls(env.factory, sent, clock_at(NOW), s)
    return summary, sent


# ---------------------------------------------------------------- never polled


def test_a_board_that_was_never_polled_is_due(env: Env) -> None:
    board_id = board(env)
    assert due(env) == [(board_id, Ats.GREENHOUSE)]


def test_nothing_is_due_without_boards(env: Env) -> None:
    assert due(env) == []


# ---------------------------------------------------------------- tiers


def test_normal_board_polled_recently_is_not_due(env: Env) -> None:
    board(env, last_polled_at=ago(hours=5))
    assert due(env) == []


def test_normal_board_polled_a_full_interval_ago_is_due(env: Env) -> None:
    board_id = board(env, last_polled_at=ago(hours=6))
    assert [b for b, _ in due(env)] == [board_id]


def test_a_board_due_within_one_dispatch_step_goes_out_now(env: Env) -> None:
    # due in 3 minutes: a 5 minute dispatcher would otherwise send it 2 minutes late
    board_id = board(env, last_polled_at=ago(hours=5, minutes=57))
    assert [b for b, _ in due(env)] == [board_id]


def test_a_board_due_in_more_than_one_dispatch_step_waits(env: Env) -> None:
    board(env, last_polled_at=ago(hours=5, minutes=50))
    assert due(env) == []


def test_watchlisted_board_is_polled_at_the_fast_interval(env: Env) -> None:
    board_id = board(env, watchlisted=True, last_polled_at=ago(minutes=45))
    assert [b for b, _ in due(env)] == [board_id]


def test_watchlisted_board_polled_a_few_minutes_ago_is_not_due(env: Env) -> None:
    board(env, watchlisted=True, last_polled_at=ago(minutes=20))
    assert due(env) == []


def test_watchlist_beats_a_stored_slow_tier(env: Env) -> None:
    board_id = board(env, watchlisted=True, tier=BoardTier.STALE, last_polled_at=ago(hours=1))
    assert [b for b, _ in due(env)] == [board_id]


def test_not_watchlisted_board_is_not_fast(env: Env) -> None:
    board(env, last_polled_at=ago(hours=1))
    assert due(env) == []


def test_a_stored_fast_tier_is_treated_as_fast(env: Env) -> None:
    board_id = board(env, tier=BoardTier.FAST, last_polled_at=ago(hours=1))
    assert [b for b, _ in due(env)] == [board_id]


def test_stale_board_is_polled_daily(env: Env) -> None:
    recent = board(env, token="a", tier=BoardTier.STALE, last_polled_at=ago(hours=23))
    old = board(env, token="b", tier=BoardTier.STALE, last_polled_at=ago(hours=24, minutes=1))
    assert recent
    assert [b for b, _ in due(env)] == [old]


def test_intervals_come_from_the_settings(env: Env) -> None:
    board_id = board(env, last_polled_at=ago(hours=2))
    assert due(env) == []
    quick = make_settings(normal_every=timedelta(hours=1))
    assert [b for b, _ in due(env, quick)] == [board_id]


# ---------------------------------------------------------------- statuses


@pytest.mark.parametrize("status", [BoardStatus.OK, BoardStatus.STALE, BoardStatus.UNHEALTHY])
def test_pollable_statuses_are_due(env: Env, status: BoardStatus) -> None:
    board_id = board(env, status=status)
    assert [b for b, _ in due(env)] == [board_id]


@pytest.mark.parametrize(
    "status", [BoardStatus.PAUSED, BoardStatus.OFF, BoardStatus.PENDING_REVIEW]
)
def test_blocked_off_and_unchecked_boards_are_never_due(env: Env, status: BoardStatus) -> None:
    board(env, status=status)
    board(env, status=status, token="old", last_polled_at=ago(days=30))
    assert due(env) == []


# ---------------------------------------------------------------- order and shape


def test_due_boards_come_back_in_id_order_with_their_hiring_system(env: Env) -> None:
    first = board(env, ats=Ats.LEVER, token="first-co")
    second = board(env, ats=Ats.GREENHOUSE, token="second")
    third = board(env, ats=Ats.COMEET, token="third")
    assert due(env) == [(first, Ats.LEVER), (second, Ats.GREENHOUSE), (third, Ats.COMEET)]


def test_the_hiring_system_is_an_ats_value_not_a_string(env: Env) -> None:
    board(env, ats=Ats.LEVER, token="first-co")
    ((_, ats),) = due(env)
    assert isinstance(ats, Ats)


# ---------------------------------------------------------------- dispatch


def test_dispatch_sends_each_due_board_once_with_its_hiring_system(env: Env) -> None:
    gh = board(env, ats=Ats.GREENHOUSE, token="g")
    lv = board(env, ats=Ats.LEVER, token="l-co")
    board(env, token="polled", last_polled_at=ago(minutes=1))
    summary, sent = dispatch(env)
    assert sent.calls == [(gh, Ats.GREENHOUSE), (lv, Ats.LEVER)]
    assert summary.due == 2
    assert summary.skipped_no_token == 0


def test_dispatch_counts_how_many_went_to_each_queue(env: Env) -> None:
    board(env, ats=Ats.GREENHOUSE, token="g1")
    board(env, ats=Ats.GREENHOUSE, token="g2")
    board(env, ats=Ats.LEVER, token="l-co")
    board(env, ats=Ats.COMEET, token="c-co")
    summary, _ = dispatch(env)
    assert summary.queued.get(Queue.GREENHOUSE, 0) == 2
    assert summary.queued.get(Queue.LEVER, 0) == 1
    assert summary.queued.get(Queue.COMEET, 0) == 1
    assert summary.queued.get(Queue.CONTROL, 0) == 0


def test_dispatch_with_nothing_due_sends_nothing(env: Env) -> None:
    board(env, last_polled_at=ago(minutes=1))
    summary, sent = dispatch(env)
    assert sent.calls == []
    assert summary.due == 0
    assert sum(summary.queued.values()) == 0


def test_comeet_board_without_an_api_token_is_not_sent(env: Env) -> None:
    with_token = board(env, ats=Ats.COMEET, token="has-token")
    board(env, ats=Ats.COMEET, token="no-token", api_token=None)
    summary, sent = dispatch(env)
    assert sent.calls == [(with_token, Ats.COMEET)]
    assert summary.skipped_no_token == 1
    assert summary.queued.get(Queue.COMEET, 0) == 1


def test_comeet_board_with_an_empty_api_token_is_not_sent(env: Env) -> None:
    board(env, ats=Ats.COMEET, token="empty-token", api_token="")
    summary, sent = dispatch(env)
    assert sent.calls == []
    assert summary.skipped_no_token == 1


def test_other_boards_do_not_need_an_api_token(env: Env) -> None:
    gh = board(env, ats=Ats.GREENHOUSE, token="g", api_token=None)
    summary, sent = dispatch(env)
    assert sent.ids() == [gh]
    assert summary.skipped_no_token == 0


def test_dispatch_uses_the_given_clock(env: Env) -> None:
    board(env, last_polled_at=ago(hours=5))
    sent = Sent()
    later = clock_at(NOW + timedelta(hours=2))
    summary = dispatch_due_polls(env.factory, sent, later, S)
    assert summary.due == 1
    assert len(sent.calls) == 1


def test_dispatch_changes_no_board(env: Env) -> None:
    board_id = board(env)
    before = env.board(board_id)
    dispatch(env)
    assert env.board(board_id) == before


def test_one_query_serves_all_due_boards(env: Env) -> None:
    from sqlalchemy import event

    for n in range(6):
        board(env, token=f"acme{n}", watchlisted=n % 2 == 0)
    statements: list[str] = []

    def count(conn: object, cursor: object, statement: str, *rest: object) -> None:
        statements.append(statement)

    event.listen(env.db.core, "before_cursor_execute", count)
    try:
        with Session(env.db.core) as session:
            assert len(due_boards(session, NOW, S)) == 6
    finally:
        event.remove(env.db.core, "before_cursor_execute", count)
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert len(selects) == 1


def test_the_old_company_flag_no_longer_makes_a_board_fast(env: Env) -> None:
    board_id = board(env, last_polled_at=ago(hours=1))
    with env.db.owner.begin() as conn:
        conn.execute(text("UPDATE core.company SET watchlisted = true"))
    assert due(env) == []
    assert board_id
