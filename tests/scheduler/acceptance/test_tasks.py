"""The task functions, called directly with fakes injected: one board, guard, failures."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.orm import Session

from job_radar.companies.api import SyncAlreadyRunning
from job_radar.db.api import BoardStatus
from job_radar.feeds.api import Ats
from job_radar.scheduler import tasks
from job_radar.scheduler.api import Queue, queue_for
from tests.poller.acceptance.support import (
    GREENHOUSE_HOST,
    LEVER_HOST,
    Env,
    FakeTime,
    Site,
    feed_body,
    make_client,
)
from tests.scheduler.acceptance.support import SECRET_REDIS_URL, ago, board, make_settings
from tests.scheduler.acceptance.task_support import install

GH = f"https://{GREENHOUSE_HOST}/v1/boards"
S = make_settings()


def serve_greenhouse(site: Site, token: str) -> None:
    site.add(f"{GH}/{token}/jobs", content=feed_body(Ats.GREENHOUSE))


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch, env: Env, site: Site, clock: FakeTime) -> Any:
    client = make_client(site, clock)
    install(
        monkeypatch,
        client=client,
        raw_store=env.store,
        session_factory=env.factory,
        settings=S,
    )
    yield client
    client.close()


# ---------------------------------------------------------------- task names


@pytest.mark.parametrize(
    ("task", "name"),
    [
        (tasks.poll_board, "radar.poll_board"),
        (tasks.check_boards, "radar.check_boards"),
        (tasks.sync_companies, "radar.sync_companies"),
        (tasks.resume_paused_boards, "radar.resume_paused_boards"),
        (tasks.dispatch_due_polls, "radar.dispatch_due_polls"),
    ],
)
def test_task_names_are_stable(task: Any, name: str) -> None:
    assert task.name == name


# ---------------------------------------------------------------- poll_board


def test_poll_board_polls_exactly_that_board(env: Env, site: Site, wired: Any) -> None:
    mine = board(env, token="mine")
    other = board(env, token="other")
    serve_greenhouse(site, "mine")
    serve_greenhouse(site, "other")
    tasks.poll_board(mine)
    assert site.paths() == [f"{GREENHOUSE_HOST}/v1/boards/mine/jobs"]
    assert env.board(mine)["last_polled_at"] is not None
    assert env.board(other)["last_polled_at"] is None
    assert len(env.sources()) > 0


def test_a_second_call_within_the_guard_is_skipped(env: Env, site: Site, wired: Any) -> None:
    board_id = board(env, token="mine")
    serve_greenhouse(site, "mine")
    tasks.poll_board(board_id)
    tasks.poll_board(board_id)
    assert len(site.requests) == 1
    assert len(env.runs()) == 1


def test_a_board_polled_longer_ago_than_the_guard_is_polled_again(
    env: Env, site: Site, wired: Any
) -> None:
    board_id = board(env, token="mine", last_polled_at=ago(hours=1))
    serve_greenhouse(site, "mine")
    tasks.poll_board(board_id)
    assert len(site.requests) == 1


def test_polling_a_paused_board_does_nothing(env: Env, site: Site, wired: Any) -> None:
    board_id = board(env, token="mine", status=BoardStatus.PAUSED)
    serve_greenhouse(site, "mine")
    tasks.poll_board(board_id)
    assert site.requests == []


def test_polling_a_board_that_does_not_exist_does_not_raise(wired: Any, site: Site) -> None:
    tasks.poll_board(987654)
    assert site.requests == []


def test_an_unexpected_exception_is_logged_once_and_not_raised(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> Session:
        raise RuntimeError("database fell over")

    install(monkeypatch, session_factory=broken, settings=S)
    monkeypatch.setattr(tasks, "get_client", lambda: None)
    monkeypatch.setattr(tasks, "get_raw_store", lambda: None)
    caplog.set_level(logging.DEBUG)
    tasks.poll_board(1)
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errors) == 1


def test_a_blocked_board_is_not_an_error(env: Env, site: Site, wired: Any) -> None:
    board_id = board(env, token="mine")
    site.add(f"{GH}/mine/jobs", status=403, content=b"denied")
    tasks.poll_board(board_id)
    assert env.board(board_id)["status"] == BoardStatus.PAUSED.value


def test_a_failed_fetch_is_not_an_error(
    env: Env, site: Site, wired: Any, caplog: pytest.LogCaptureFixture
) -> None:
    board_id = board(env, token="mine")
    site.add(f"{GH}/mine/jobs", status=500, content=b"boom")
    caplog.set_level(logging.DEBUG)
    tasks.poll_board(board_id)
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


# ---------------------------------------------------------------- check_boards


def test_check_boards_checks_only_its_hiring_system(env: Env, site: Site, wired: Any) -> None:
    gh = env.new_board(Ats.GREENHOUSE, "acme", company="Acme Robotics")
    lv = env.new_board(Ats.LEVER, "acme-robotics", company="Acme Robotics")
    site.add_json(f"{GH}/acme", {"name": "Acme Robotics"})
    site.add(f"https://{LEVER_HOST}/v0/postings/acme-robotics", content=b"[]")
    tasks.check_boards(Ats.LEVER.value)
    assert env.board(lv)["status"] == BoardStatus.OK.value
    assert env.board(gh)["status"] == BoardStatus.PENDING_REVIEW.value
    assert site.hosts() == [LEVER_HOST]


# ---------------------------------------------------------------- sync and resume


def test_sync_that_is_already_running_is_logged_and_does_not_raise(
    monkeypatch: pytest.MonkeyPatch, env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    def locked(*args: Any, **kwargs: Any) -> Any:
        raise SyncAlreadyRunning("another sync holds the lock")

    install(monkeypatch, session_factory=env.factory, settings=S)
    monkeypatch.setattr(tasks, "sync_techmap", locked)
    monkeypatch.setattr(tasks, "TechmapRepo", lambda *a, **k: object(), raising=False)
    caplog.set_level(logging.DEBUG)
    tasks.sync_companies()
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert caplog.records


def test_resume_task_resumes_old_paused_boards(monkeypatch: pytest.MonkeyPatch, env: Env) -> None:
    install(monkeypatch, session_factory=env.factory, settings=S)
    board_id = board(env, status=BoardStatus.PAUSED, last_polled_at=ago(days=3))
    tasks.resume_paused_boards()
    assert env.board(board_id)["status"] == BoardStatus.OK.value


# ---------------------------------------------------------------- dispatch task


def test_dispatch_task_sends_one_poll_per_due_board_to_its_own_queue(
    monkeypatch: pytest.MonkeyPatch, env: Env
) -> None:
    install(monkeypatch, session_factory=env.factory, settings=S)
    sent: list[tuple[list[Any], str]] = []

    def apply_async(args: list[Any] | None = None, kwargs: Any = None, **options: Any) -> None:
        sent.append((list(args or []), str(options.get("queue"))))

    monkeypatch.setattr(tasks.poll_board, "apply_async", apply_async)
    gh = board(env, ats=Ats.GREENHOUSE, token="g")
    lv = board(env, ats=Ats.LEVER, token="l-co")
    board(env, token="recent", last_polled_at=datetime.now(UTC) - timedelta(minutes=1))
    tasks.dispatch_due_polls()
    assert sent == [
        ([gh], queue_for(Ats.GREENHOUSE).value),
        ([lv], queue_for(Ats.LEVER).value),
    ]


def test_dispatch_task_never_sends_to_the_control_queue(
    monkeypatch: pytest.MonkeyPatch, env: Env
) -> None:
    install(monkeypatch, session_factory=env.factory, settings=S)
    queues: list[str] = []
    monkeypatch.setattr(
        tasks.poll_board,
        "apply_async",
        lambda args=None, kwargs=None, **o: queues.append(str(o.get("queue"))),
    )
    for ats, token in ((Ats.GREENHOUSE, "g"), (Ats.LEVER, "l-co"), (Ats.COMEET, "c-co")):
        board(env, ats=ats, token=token)
    tasks.dispatch_due_polls()
    assert Queue.CONTROL.value not in queues
    assert sorted(queues) == sorted(queue_for(a).value for a in Ats)


# ---------------------------------------------------------------- logs


def test_task_logs_name_the_board_and_have_no_url_or_redis_url(
    env: Env, site: Site, wired: Any, caplog: pytest.LogCaptureFixture
) -> None:
    board_id = board(env, token="mine")
    serve_greenhouse(site, "mine")
    caplog.set_level(logging.DEBUG)
    tasks.poll_board(board_id)
    text = caplog.text
    assert str(board_id) in text
    assert "content=true" not in text
    assert "?" not in "".join(r.getMessage() for r in caplog.records if "http" in r.getMessage())
    assert "hunter2-secret" not in text
    assert SECRET_REDIS_URL not in text


def test_dispatch_logs_do_not_contain_the_redis_url(
    monkeypatch: pytest.MonkeyPatch, env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    install(
        monkeypatch,
        session_factory=env.factory,
        settings=make_settings(redis_url=SECRET_REDIS_URL),
    )
    monkeypatch.setattr(tasks.poll_board, "apply_async", lambda args=None, kwargs=None, **o: None)
    board(env, ats=Ats.COMEET, token="no-token", api_token=None)
    board(env, token="g")
    caplog.set_level(logging.DEBUG)
    tasks.dispatch_due_polls()
    assert "hunter2-secret" not in caplog.text
    assert "redis://" not in caplog.text
    assert "?" not in "".join(r.getMessage() for r in caplog.records if "http" in r.getMessage())


def test_comeet_boards_without_a_token_are_logged_as_one_count_not_one_line_each(
    monkeypatch: pytest.MonkeyPatch, env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    install(monkeypatch, session_factory=env.factory, settings=S)
    monkeypatch.setattr(tasks.poll_board, "apply_async", lambda args=None, kwargs=None, **o: None)
    for n in range(4):
        board(env, ats=Ats.COMEET, token=f"no-token-{n}", api_token=None)
    caplog.set_level(logging.DEBUG, logger="job_radar")
    tasks.dispatch_due_polls()
    mentions = [r for r in caplog.records if "no-token-" in r.getMessage()]
    assert mentions == []
