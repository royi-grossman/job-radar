"""The fixed label sets mirror the enums of the code they describe."""

from job_radar.classify.api import Verdict
from job_radar.db.api import Ats, BoardStatus, RunStatus
from job_radar.events.api import Outcome, Topic
from job_radar.obs import _labels


def test_hiring_systems_are_the_known_ones() -> None:
    assert {a.value for a in Ats} == _labels.HIRING_SYSTEMS


def test_poll_outcomes_are_the_run_statuses_and_two_more() -> None:
    finished = {s.value for s in RunStatus} - {RunStatus.RUNNING.value}
    assert finished | {"error", "not_fetched"} == _labels.POLL_OUTCOMES


def test_topics_are_the_event_topics() -> None:
    assert {t.value for t in Topic} == _labels.TOPICS


def test_handle_outcomes_are_the_ones_that_deal_with_an_event() -> None:
    dealt_with = {o.value for o in Outcome} - {Outcome.IDLE.value, Outcome.PAUSED.value}
    assert dealt_with == _labels.HANDLE_OUTCOMES


def test_verdicts_and_board_statuses_are_complete() -> None:
    assert {v.value for v in Verdict} == _labels.VERDICTS
    assert {s.value for s in BoardStatus} == _labels.BOARD_STATUSES


def test_a_value_outside_a_set_becomes_other() -> None:
    assert _labels.pick("lever", _labels.HIRING_SYSTEMS) == "lever"
    assert _labels.pick("https://x.example/?q=1", _labels.HIRING_SYSTEMS) == "other"
