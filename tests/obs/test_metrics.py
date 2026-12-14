"""Metric labels come from fixed sets, whatever the caller passes."""

from job_radar.obs import _labels
from job_radar.obs import api as obs
from tests.telemetry import Telemetry


def test_a_poll_is_counted_by_system_and_outcome(telemetry: Telemetry) -> None:
    obs.poll_finished("lever", "ok", 0.4, new=3, changed=2, closed=1)

    assert telemetry.points("radar.polls") == [({"hiring_system": "lever", "outcome": "ok"}, 1)]
    assert sorted((a["change"], v) for a, v in telemetry.points("radar.postings")) == [
        ("changed", 2),
        ("closed", 1),
        ("new", 3),
    ]
    assert telemetry.points("radar.poll.duration") == [({"hiring_system": "lever"}, 0.4)]


def test_unknown_values_become_other(telemetry: Telemetry) -> None:
    obs.poll_finished("https://x.example/?q=1", "a very odd outcome", 0.1)
    obs.events_published("https://x.example/?q=1", 1)
    obs.events_handled("not a consumer name", "elsewhere")
    obs.classified(0.001, "maybe")

    labels = [
        attributes
        for metric in (
            "radar.polls",
            "radar.events.published",
            "radar.events.handled",
            "radar.verdicts",
        )
        for attributes, _ in telemetry.points(metric)
    ]
    assert labels
    for attributes in labels:
        assert set(attributes.values()) == {"other"}


def test_every_label_value_comes_from_its_fixed_set(telemetry: Telemetry) -> None:
    obs.poll_finished("greenhouse", "failed", 1.0, new=1)
    obs.events_published("posting.classified", 2)
    obs.events_handled("classifier-v1", "dead_lettered")
    obs.classified(0.002, "unfit")

    allowed = {
        "hiring_system": _labels.HIRING_SYSTEMS,
        "outcome": _labels.POLL_OUTCOMES | _labels.HANDLE_OUTCOMES,
        "change": set(_labels.POSTING_CHANGES),
        "topic": _labels.TOPICS,
        "value": _labels.VERDICTS,
        "consumer": {"classifier-v1"},
    }
    names = (
        "radar.polls",
        "radar.postings",
        "radar.events.published",
        "radar.events.handled",
        "radar.verdicts",
    )
    for metric in names:
        for attributes, _ in telemetry.points(metric):
            for key, value in attributes.items():
                assert value in allowed[key], (metric, key, value)


def test_lag_is_reported_per_consumer_and_topic(telemetry: Telemetry) -> None:
    obs.watch_lag(lambda: [("classifier-v1", "posting.discovered", 12)])

    assert telemetry.points("radar.consumer.lag") == [
        ({"consumer": "classifier-v1", "topic": "posting.discovered"}, 12)
    ]


def test_a_failing_lag_reader_is_ignored(telemetry: Telemetry) -> None:
    def broken() -> list[tuple[str, str, int]]:
        raise RuntimeError("the broker is gone")

    obs.watch_lag(broken)
    obs.watch_lag(lambda: [("classifier-v1", "source.run", 1)])

    assert len(telemetry.points("radar.consumer.lag")) == 1
