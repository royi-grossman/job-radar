from datetime import timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from job_radar.db.api import Ats
from job_radar.scheduler.api import Queue, ScheduleSettings, dispatch_due_polls, due_boards
from tests.conftest import MigratedDb
from tests.scheduler.unit.helpers import NOW, SETTINGS, add_board, ago


def due_ids(session: Session, s: ScheduleSettings = SETTINGS) -> list[int]:
    return [board_id for board_id, _ in due_boards(session, NOW, s)]


def test_a_board_that_was_never_polled_is_due(session: Session) -> None:
    board = add_board(session)
    assert due_boards(session, NOW, SETTINGS) == [(board, Ats.GREENHOUSE)]


def test_a_recently_polled_normal_board_is_not_due(session: Session) -> None:
    add_board(session, last_polled_at=ago(hours=1))
    assert due_ids(session) == []


def test_a_normal_board_is_due_after_its_interval(session: Session) -> None:
    board = add_board(session, last_polled_at=ago(hours=6, minutes=1))
    assert due_ids(session) == [board]


def test_a_board_due_within_one_dispatch_step_goes_out_now(session: Session) -> None:
    early = add_board(session, token="early", last_polled_at=ago(hours=5, minutes=57))
    add_board(session, token="late", last_polled_at=ago(hours=5, minutes=50))
    assert due_ids(session) == [early]


def test_a_stale_board_waits_a_day(session: Session) -> None:
    add_board(session, tier="stale", token="a", last_polled_at=ago(hours=7))
    due = add_board(session, tier="stale", token="b", last_polled_at=ago(hours=24))
    assert due_ids(session) == [due]


def test_a_watched_company_is_polled_every_half_hour(
    session: Session, migrated_db: MigratedDb
) -> None:
    owner = migrated_db.owner
    due = add_board(session, watched_by=owner, token="a", last_polled_at=ago(minutes=30))
    add_board(session, watched_by=owner, token="b", last_polled_at=ago(minutes=10))
    add_board(session, token="c", last_polled_at=ago(minutes=30))
    assert due_ids(session) == [due]


def test_a_stored_fast_tier_is_polled_every_half_hour(session: Session) -> None:
    due = add_board(session, tier="fast", last_polled_at=ago(minutes=31))
    assert due_ids(session) == [due]


@pytest.mark.parametrize("status", ["ok", "stale", "unhealthy"])
def test_pollable_statuses_are_due(session: Session, status: str) -> None:
    board = add_board(session, status=status)
    assert due_ids(session) == [board]


@pytest.mark.parametrize("status", ["paused", "off", "pending_review"])
def test_other_statuses_are_never_due(session: Session, status: str) -> None:
    add_board(session, status=status)
    assert due_ids(session) == []


def test_intervals_follow_the_settings(session: Session) -> None:
    add_board(session, last_polled_at=ago(hours=2))
    s = ScheduleSettings(redis_url="x", normal_every=timedelta(hours=1))
    assert len(due_ids(session, s)) == 1


def test_due_boards_come_in_id_order(session: Session) -> None:
    ids = [
        add_board(session, token=f"b{i}", ats=a)
        for i, a in enumerate(["lever", "comeet", "greenhouse"])
    ]
    assert due_ids(session) == ids


def test_dispatch_sends_each_due_board_to_its_queue(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    gh = add_board(session, ats="greenhouse", token="a")
    lever = add_board(session, ats="lever", token="b")
    comeet = add_board(session, ats="comeet", token="c", extra={"api_token": "t"})
    add_board(session, token="d", last_polled_at=ago(minutes=1))
    sent: list[tuple[int, Ats]] = []
    summary = dispatch_due_polls(
        session_factory, lambda i, a: sent.append((i, a)), lambda: NOW, SETTINGS
    )
    assert sent == [(gh, Ats.GREENHOUSE), (lever, Ats.LEVER), (comeet, Ats.COMEET)]
    assert summary.due == 3
    assert summary.queued == {Queue.GREENHOUSE: 1, Queue.LEVER: 1, Queue.COMEET: 1}
    assert summary.skipped_no_token == 0


@pytest.mark.parametrize("extra", [{}, {"api_token": ""}, {"api_token": None}])
def test_a_comeet_board_without_a_token_is_counted_not_sent(
    session: Session, session_factory: sessionmaker[Session], extra: dict[str, str | None]
) -> None:
    add_board(session, ats="comeet", token="c", extra=extra)
    sent: list[tuple[int, Ats]] = []
    summary = dispatch_due_polls(
        session_factory, lambda i, a: sent.append((i, a)), lambda: NOW, SETTINGS
    )
    assert sent == []
    assert summary.skipped_no_token == 1
    assert summary.queued == {}
    assert summary.due == sum(summary.queued.values()) + summary.skipped_no_token


def test_dispatch_with_nothing_due_sends_nothing(session_factory: sessionmaker[Session]) -> None:
    sent: list[tuple[int, Ats]] = []
    summary = dispatch_due_polls(
        session_factory, lambda i, a: sent.append((i, a)), lambda: NOW, SETTINGS
    )
    assert (sent, summary.due) == ([], 0)


def test_a_comeet_board_without_a_token_is_still_listed_as_due(session: Session) -> None:
    board = add_board(session, ats="comeet", token="c")
    assert due_boards(session, NOW, SETTINGS) == [(board, Ats.COMEET)]


def test_due_counts_every_due_board_including_those_not_sent(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    add_board(session, ats="greenhouse", token="a")
    add_board(session, ats="comeet", token="b")
    summary = dispatch_due_polls(session_factory, lambda i, a: None, lambda: NOW, SETTINGS)
    assert summary.due == 2
    assert summary.due == sum(summary.queued.values()) + summary.skipped_no_token
