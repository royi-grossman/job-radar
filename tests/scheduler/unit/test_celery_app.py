from datetime import timedelta
from typing import Any

import pytest

from job_radar.db.api import Ats
from job_radar.scheduler.api import Queue, ScheduleSettings, make_celery, queue_for
from job_radar.scheduler.timetable import beat_schedule, route_task

S = ScheduleSettings(redis_url="redis://127.0.0.1:6379/0")


def by_task(task: str, s: ScheduleSettings = S) -> list[dict[str, Any]]:
    return [e for e in beat_schedule(s).values() if e["task"] == task]


def test_the_dispatcher_runs_on_the_control_queue_every_dispatch_step() -> None:
    (entry,) = by_task(
        "radar.dispatch_due_polls", ScheduleSettings("x", dispatch_every=timedelta(minutes=2))
    )
    assert entry["schedule"] == timedelta(minutes=2)
    assert entry["options"] == {"queue": "control"}


def test_there_is_one_board_check_per_hiring_system_on_its_own_queue() -> None:
    entries = by_task("radar.check_boards")
    assert {e["args"][0]: e["options"]["queue"] for e in entries} == {
        ats.value: queue_for(ats).value for ats in Ats
    }


def test_the_company_sync_runs_daily_at_the_configured_time() -> None:
    (entry,) = by_task("radar.sync_companies", ScheduleSettings("x", sync_at="04:15"))
    assert (entry["schedule"].hour, entry["schedule"].minute) == ({4}, {15})


def test_paused_boards_are_resumed_every_hour() -> None:
    (entry,) = by_task("radar.resume_paused_boards")
    assert entry["schedule"] == timedelta(hours=1)


def test_the_app_is_set_up_for_one_job_at_a_time_without_results() -> None:
    conf = make_celery(S).conf
    assert conf.worker_concurrency == 1
    assert conf.worker_prefetch_multiplier == 1
    assert conf.task_acks_late is False
    assert conf.task_ignore_result is True
    assert conf.task_time_limit == S.task_time_limit_s
    assert conf.timezone == "Asia/Jerusalem"
    assert conf.broker_url == S.redis_url


@pytest.mark.parametrize("ats", list(Ats))
def test_a_board_check_is_routed_by_its_hiring_system(ats: Ats) -> None:
    assert route_task("radar.check_boards", [ats.value]) == {"queue": queue_for(ats).value}
    assert route_task("radar.check_boards", [], {"ats": ats.value}) == {
        "queue": queue_for(ats).value
    }


@pytest.mark.parametrize(
    "name", ["radar.dispatch_due_polls", "radar.sync_companies", "radar.resume_paused_boards"]
)
def test_timetable_tasks_are_routed_to_control(name: str) -> None:
    assert route_task(name, []) == {"queue": Queue.CONTROL.value}


def test_a_poll_has_no_route_of_its_own() -> None:
    assert route_task("radar.poll_board", [7]) is None
