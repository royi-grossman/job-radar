"""Resuming paused boards, and checking pending boards of one hiring system."""

import logging
from datetime import timedelta

import pytest

from job_radar.db.api import BoardStatus
from job_radar.feeds.api import Ats
from job_radar.poller.api import CheckOutcome, check_pending_boards
from job_radar.scheduler.api import ScheduleSettings, resume_paused_boards
from tests.poller.acceptance.support import (
    GREENHOUSE_HOST,
    LEVER_HOST,
    Env,
    FakeTime,
    Site,
    make_client,
)
from tests.scheduler.acceptance.support import NOW, ago, board, clock_at, make_settings

S = make_settings()
GH = f"https://{GREENHOUSE_HOST}/v1/boards"


def resume(env: Env, s: ScheduleSettings = S) -> int:
    return resume_paused_boards(env.factory, clock_at(NOW), s)


# ---------------------------------------------------------------- resume


def test_board_paused_for_more_than_a_day_comes_back(env: Env) -> None:
    board_id = board(env, status=BoardStatus.PAUSED, last_polled_at=ago(hours=25))
    assert resume(env) == 1
    assert env.board(board_id)["status"] == BoardStatus.OK.value


def test_board_paused_for_less_than_a_day_stays_paused(env: Env) -> None:
    board_id = board(env, status=BoardStatus.PAUSED, last_polled_at=ago(hours=23))
    assert resume(env) == 0
    assert env.board(board_id)["status"] == BoardStatus.PAUSED.value


def test_paused_board_that_was_never_polled_goes_back_to_review(env: Env) -> None:
    board_id = board(env, status=BoardStatus.PAUSED)
    assert resume(env) == 1
    assert env.board(board_id)["status"] == BoardStatus.PENDING_REVIEW.value


@pytest.mark.parametrize(
    "status",
    [
        BoardStatus.OFF,
        BoardStatus.PENDING_REVIEW,
        BoardStatus.OK,
        BoardStatus.STALE,
        BoardStatus.UNHEALTHY,
    ],
)
def test_other_statuses_are_never_touched(env: Env, status: BoardStatus) -> None:
    board_id = board(env, status=status, last_polled_at=ago(days=30))
    before = env.board(board_id)
    assert resume(env) == 0
    assert env.board(board_id) == before


def test_resume_counts_only_the_boards_it_resumed(env: Env) -> None:
    old = [
        board(env, status=BoardStatus.PAUSED, token=f"old{n}", last_polled_at=ago(days=2))
        for n in range(3)
    ]
    recent = board(env, status=BoardStatus.PAUSED, token="recent", last_polled_at=ago(hours=1))
    board(env, status=BoardStatus.OFF, token="off", last_polled_at=ago(days=9))
    assert resume(env) == 3
    assert {env.board(b)["status"] for b in old} == {BoardStatus.OK.value}
    assert env.board(recent)["status"] == BoardStatus.PAUSED.value


def test_a_second_run_resumes_nothing_more(env: Env) -> None:
    board(env, status=BoardStatus.PAUSED, last_polled_at=ago(days=2))
    assert resume(env) == 1
    assert resume(env) == 0


def test_the_wait_comes_from_the_settings(env: Env) -> None:
    board_id = board(env, status=BoardStatus.PAUSED, last_polled_at=ago(hours=3))
    assert resume(env) == 0
    short = make_settings(resume_paused_after=timedelta(hours=2))
    assert resume(env, short) == 1
    assert env.board(board_id)["status"] == BoardStatus.OK.value


def test_resume_touches_only_the_status(env: Env) -> None:
    board_id = board(env, status=BoardStatus.PAUSED, last_polled_at=ago(days=2))
    before = env.board(board_id)
    resume(env)
    after = env.board(board_id)
    changed = {key for key in before if before[key] != after[key]}
    assert changed <= {"status", "updated_at"}
    assert "status" in changed


def test_resume_logs_the_count_and_the_ids(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    first = board(env, status=BoardStatus.PAUSED, token="a", last_polled_at=ago(days=2))
    second = board(env, status=BoardStatus.PAUSED, token="b", last_polled_at=ago(days=2))
    resume(env)
    assert str(first) in caplog.text
    assert str(second) in caplog.text


def test_resume_with_nothing_paused_returns_zero(env: Env) -> None:
    assert resume(env) == 0


# ---------------------------------------------------------------- checks by hiring system


def gh_name(site: Site, token: str, name: str) -> None:
    site.add_json(f"{GH}/{token}", {"name": name})


def test_checking_one_hiring_system_leaves_the_others_pending(
    env: Env, site: Site, clock: FakeTime
) -> None:
    gh = env.new_board(Ats.GREENHOUSE, "acme", company="Acme Robotics")
    lv = env.new_board(Ats.LEVER, "acme-robotics", company="Acme Robotics")
    gh_name(site, "acme", "Acme Robotics")
    site.add(f"https://{LEVER_HOST}/v0/postings/acme-robotics", content=b"[]")
    with make_client(site, clock) as client:
        checks = check_pending_boards(env.factory, client, ats=Ats.LEVER)
    assert [(c.board_id, c.outcome) for c in checks] == [(lv, CheckOutcome.APPROVED)]
    assert env.board(lv)["status"] == BoardStatus.OK.value
    assert env.board(gh)["status"] == BoardStatus.PENDING_REVIEW.value
    assert site.hosts() == [LEVER_HOST]


def test_checking_greenhouse_does_not_touch_lever_boards(
    env: Env, site: Site, clock: FakeTime
) -> None:
    gh = env.new_board(Ats.GREENHOUSE, "acme", company="Acme Robotics")
    lv = env.new_board(Ats.LEVER, "acme-robotics", company="Acme Robotics")
    gh_name(site, "acme", "Acme Robotics")
    with make_client(site, clock) as client:
        checks = check_pending_boards(env.factory, client, ats=Ats.GREENHOUSE)
    assert [c.board_id for c in checks] == [gh]
    assert env.board(lv)["status"] == BoardStatus.PENDING_REVIEW.value


def test_without_a_filter_every_hiring_system_is_checked(
    env: Env, site: Site, clock: FakeTime
) -> None:
    gh = env.new_board(Ats.GREENHOUSE, "acme", company="Acme Robotics")
    lv = env.new_board(Ats.LEVER, "acme-robotics", company="Acme Robotics")
    gh_name(site, "acme", "Acme Robotics")
    with make_client(site, clock) as client:
        checks = check_pending_boards(env.factory, client)
    assert sorted(c.board_id for c in checks) == sorted([gh, lv])


def test_a_filtered_check_with_nothing_pending_gives_an_empty_list(
    env: Env, site: Site, clock: FakeTime
) -> None:
    env.new_board(Ats.GREENHOUSE, "acme")
    with make_client(site, clock) as client:
        assert check_pending_boards(env.factory, client, ats=Ats.COMEET) == []
    assert site.requests == []


def test_limit_applies_within_the_filtered_hiring_system(
    env: Env, site: Site, clock: FakeTime
) -> None:
    env.new_board(Ats.GREENHOUSE, "acme", company="Acme Robotics")
    lever = [
        env.new_board(Ats.LEVER, f"acme-robotics{n}", company="Acme Robotics") for n in range(3)
    ]
    with make_client(site, clock) as client:
        checks = check_pending_boards(env.factory, client, ats=Ats.LEVER, limit=2)
    assert [c.board_id for c in checks] == sorted(lever)[:2]
