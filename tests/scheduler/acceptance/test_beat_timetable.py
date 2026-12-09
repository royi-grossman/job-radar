"""The Celery app built from settings: worker options, Beat entries, routing."""

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest

from job_radar.feeds.api import Ats
from job_radar.scheduler.api import Queue, ScheduleSettings, make_celery, queue_for
from tests.scheduler.acceptance.support import make_settings

POLL = "radar.poll_board"
DISPATCH = "radar.dispatch_due_polls"
CHECK = "radar.check_boards"
SYNC = "radar.sync_companies"
RESUME = "radar.resume_paused_boards"


def seconds_of(schedule: Any) -> float:
    """Seconds between runs, whether Beat was given a timedelta, a number or a schedule."""
    if isinstance(schedule, timedelta):
        return schedule.total_seconds()
    if isinstance(schedule, int | float):
        return float(schedule)
    return float(schedule.run_every.total_seconds())


def entries(settings: ScheduleSettings) -> list[dict[str, Any]]:
    app = make_celery(settings)
    return [dict(entry) for entry in app.conf.beat_schedule.values()]


def of_task(settings: ScheduleSettings, task: str) -> list[dict[str, Any]]:
    return [entry for entry in entries(settings) if entry["task"] == task]


def queue_of(entry: dict[str, Any]) -> str | None:
    options = entry.get("options") or {}
    return options.get("queue")


# ---------------------------------------------------------------- worker options


def test_worker_options() -> None:
    conf = make_celery(make_settings(task_time_limit_s=123)).conf
    assert conf.worker_concurrency == 1
    assert conf.worker_prefetch_multiplier == 1
    assert conf.task_acks_late is False
    assert conf.task_time_limit == 123
    assert conf.task_ignore_result is True
    assert conf.timezone == "Asia/Jerusalem"
    assert conf.broker_connection_retry_on_startup is True


def test_only_json_is_accepted() -> None:
    conf = make_celery(make_settings()).conf
    assert conf.task_serializer == "json"
    assert list(conf.accept_content) == ["json"]


def test_there_is_no_result_backend() -> None:
    assert not make_celery(make_settings()).conf.result_backend


def test_broker_is_the_redis_url_from_the_settings() -> None:
    s = make_settings(redis_url="redis://localhost:6390/3")
    assert make_celery(s).conf.broker_url == "redis://localhost:6390/3"


# ---------------------------------------------------------------- beat entries


def test_dispatcher_runs_every_dispatch_interval_on_the_control_queue() -> None:
    s = make_settings(dispatch_every=timedelta(minutes=7))
    (entry,) = of_task(s, DISPATCH)
    assert seconds_of(entry["schedule"]) == 7 * 60
    assert queue_of(entry) == Queue.CONTROL


def test_one_board_check_entry_per_hiring_system() -> None:
    s = make_settings(check_every=timedelta(hours=4))
    found = of_task(s, CHECK)
    assert sorted(entry["args"][0] for entry in found) == sorted(ats.value for ats in Ats)
    for entry in found:
        assert seconds_of(entry["schedule"]) == 4 * 3600
        assert queue_of(entry) == queue_for(Ats(entry["args"][0]))


def test_company_sync_runs_daily_at_the_configured_time_on_the_control_queue() -> None:
    s = make_settings(sync_at="04:30")
    (entry,) = of_task(s, SYNC)
    schedule = entry["schedule"]
    assert schedule.hour == {4}
    assert schedule.minute == {30}
    assert queue_of(entry) == Queue.CONTROL


def test_paused_boards_are_resumed_hourly_on_the_control_queue() -> None:
    (entry,) = of_task(make_settings(), RESUME)
    assert seconds_of(entry["schedule"]) == 3600
    assert queue_of(entry) == Queue.CONTROL


def test_timetable_is_built_from_the_settings_not_hard_coded() -> None:
    default = {
        (e["task"], str(e.get("args"))): seconds_of_or_none(e) for e in entries(make_settings())
    }
    changed = {
        (e["task"], str(e.get("args"))): seconds_of_or_none(e)
        for e in entries(
            make_settings(dispatch_every=timedelta(minutes=2), check_every=timedelta(hours=1))
        )
    }
    assert default != changed


def seconds_of_or_none(entry: dict[str, Any]) -> float | None:
    try:
        return seconds_of(entry["schedule"])
    except AttributeError:
        return None


def test_no_entry_polls_a_board_directly() -> None:
    assert of_task(make_settings(), POLL) == []


def test_every_beat_entry_names_a_queue() -> None:
    allowed = {q.value for q in Queue}
    for entry in entries(make_settings()):
        assert queue_of(entry) in allowed


# ---------------------------------------------------------------- routing


@pytest.fixture
def router() -> Iterator[Any]:
    conf = make_celery(make_settings()).conf
    routes = conf.task_routes

    def route(task: str, args: list[Any]) -> str | None:
        if callable(routes):
            found = routes(task, args, {}, {})
        else:
            found = routes.get(task)
            if found is None:
                return None
        return found.get("queue") if isinstance(found, dict) else found

    yield route


@pytest.mark.parametrize("task", [DISPATCH, SYNC, RESUME])
def test_timetable_tasks_go_to_the_control_queue(router: Any, task: str) -> None:
    assert router(task, []) == Queue.CONTROL


@pytest.mark.parametrize("ats", list(Ats))
def test_board_checks_go_to_the_queue_of_their_hiring_system(router: Any, ats: Ats) -> None:
    assert router(CHECK, [ats.value]) == queue_for(ats)
