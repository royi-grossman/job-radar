"""One trace follows an event from the code that wrote it, through the outbox row, the relay
and Kafka, to the consumer. Retries, dead letters and redrives keep it; a missing or broken
trace context only means that the consumer starts a new trace.
"""

import time

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.events.api import Event, Outcome, TemporaryError, Topic, enqueue, redrive
from job_radar.obs import api as obs
from job_radar.settings import ObsSettings
from tests.events.acceptance.support import (
    EventsEnv,
    Probe,
    drain,
    enqueue_commit,
    produce_raw,
    read_topic,
    step_until,
)
from tests.telemetry import Telemetry, installed

pytestmark = pytest.mark.integration

DISCOVERED = Topic.POSTING_DISCOVERED
VALID = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
VALID_TRACE_ID = 0x0AF7651916CD43DD8448EB211C80319C


def _write_event_under_a_poll_span(ev: EventsEnv) -> int:
    """What the poller does: write the outbox row inside the poll's spans."""
    with (
        obs.span("poll", board_id=7, hiring_system="lever"),
        obs.span("save"),
        Session(ev.core) as session,
    ):
        event_id = enqueue(session, DISCOVERED, "5", {"posting_id": 5, "board_id": 7})
        session.commit()
    return event_id


def _stored_context(ev: EventsEnv, event_id: int) -> str | None:
    with ev.core.connect() as conn:
        value = conn.execute(
            text("SELECT trace_context FROM ops.outbox WHERE id = :id"), {"id": event_id}
        ).scalar_one()
    return None if value is None else str(value)


def test_poll_relay_and_consumer_spans_share_one_trace(ev: EventsEnv, telemetry: Telemetry) -> None:
    ev.ensure(DISCOVERED)
    event_id = _write_event_under_a_poll_span(ev)
    assert _stored_context(ev, event_id) is not None

    assert ev.relay().published == 1
    (message,) = read_topic(ev.bootstrap, ev.name(DISCOVERED))
    assert message.text("traceparent") == _stored_context(ev, event_id)

    def handler(session: Session, event: Event) -> None:
        with obs.span("classify", posting_id=5):
            session.execute(text("SELECT 1"))

    runner = ev.runner(ev.consumer_name(), (DISCOVERED,), handler)
    step_until(runner, Outcome.PROCESSED)

    names = ("poll", "save", "publish", "consume", "classify")
    spans = {name: telemetry.spans(name) for name in names}
    assert all(len(found) == 1 for found in spans.values()), spans
    assert len({found[0].context.trace_id for found in spans.values()}) == 1
    save, publish, consume, classify = (spans[n][0] for n in names[1:])
    assert publish.parent is not None and publish.parent.span_id == save.context.span_id
    assert consume.parent is not None and consume.parent.span_id == save.context.span_id
    assert classify.parent is not None and classify.parent.span_id == consume.context.span_id
    assert consume.attributes is not None
    assert consume.attributes["radar.event_id"] == event_id
    assert consume.attributes["radar.outcome"] == "processed"


def test_a_retry_and_a_dead_letter_keep_the_trace(ev: EventsEnv, telemetry: Telemetry) -> None:
    ev.ensure(DISCOVERED)
    settings = ev.with_settings(retry_base_seconds=0.0, max_attempts=1)
    for event_id in (11, 12):
        produce_raw(
            ev.bootstrap,
            ev.name(DISCOVERED),
            key=str(event_id),
            value=b'{"v":1,"replay":false,"posting_id":1}',
            event_id=event_id,
            partition=0,
            headers={"traceparent": VALID.encode("ascii")},
        )

    def script(_call: int, event: Event) -> None:
        if event.event_id == 11:
            raise TemporaryError("503")
        if event.event_id == 12:
            raise ValueError("cannot be handled")

    probe = Probe(ev.stem, script)
    runner = ev.runner(ev.consumer_name(), (DISCOVERED,), probe, settings=settings)
    outcomes = drain(runner, 2)
    assert Outcome.PARKED in outcomes and Outcome.DEAD_LETTERED in outcomes

    (parked,) = read_topic(ev.bootstrap, ev.retry_name(DISCOVERED))
    assert parked.text("traceparent") == VALID
    (dead,) = read_topic(ev.bootstrap, ev.dlq_name(DISCOVERED))
    assert dead.text("traceparent") == VALID

    # the retry runner continues the same trace
    retry_runner = ev.runner(
        ev.consumer_name(), (DISCOVERED,), Probe(ev.stem + "r"), retry=True, settings=settings
    )
    step_until(retry_runner, Outcome.PROCESSED)
    retried = [s for s in telemetry.spans("consume") if s.attributes is not None]
    assert {s.context.trace_id for s in retried if s.attributes["radar.event_id"] == 11} == {
        VALID_TRACE_ID
    }

    # a redrive republishes the dead letter with its trace context
    assert redrive(settings, DISCOVERED) == 1
    republished = [
        m for m in read_topic(ev.bootstrap, ev.name(DISCOVERED)) if m.number("event_id") == 12
    ]
    assert republished[-1].text("traceparent") == VALID


@pytest.mark.parametrize("header", [None, b"garbage", b"00-zz-zz-01", b"\xff\xfe"])
def test_a_missing_or_broken_context_still_works(
    ev: EventsEnv, telemetry: Telemetry, header: bytes | None
) -> None:
    ev.ensure(DISCOVERED)
    produce_raw(
        ev.bootstrap,
        ev.name(DISCOVERED),
        key="1",
        value=b'{"v":1,"replay":false,"posting_id":1}',
        event_id=21,
        partition=0,
        headers=None if header is None else {"traceparent": header},
    )
    runner = ev.runner(ev.consumer_name(), (DISCOVERED,), Probe(ev.stem))

    step_until(runner, Outcome.PROCESSED)

    (consume,) = telemetry.spans("consume")
    assert consume.parent is None  # a new trace


def test_an_event_written_with_no_trace_has_no_context(ev: EventsEnv) -> None:
    ev.ensure(DISCOVERED)
    event_id = enqueue_commit(ev.core, DISCOVERED, "1", {"posting_id": 1})

    assert _stored_context(ev, event_id) is None
    assert ev.relay().published == 1
    (message,) = read_topic(ev.bootstrap, ev.name(DISCOVERED))
    assert "traceparent" not in message.headers


def test_events_published_handled_and_lag_are_measured(ev: EventsEnv, telemetry: Telemetry) -> None:
    ev.ensure(DISCOVERED)
    for key in ("1", "2", "3"):
        enqueue_commit(ev.core, DISCOVERED, key, {"posting_id": int(key)})
    runner = ev.runner(ev.consumer_name(), (DISCOVERED,), Probe(ev.stem))

    assert ev.relay().published == 3
    step_until(runner, Outcome.PROCESSED)
    deadline = time.monotonic() + 15
    while not telemetry.points("radar.consumer.lag") and time.monotonic() < deadline:
        runner.step(timeout=0.2)  # the loop refreshes the lag every few seconds

    assert telemetry.points("radar.events.published") == [({"topic": DISCOVERED.value}, 3)]
    handled = {a["outcome"]: v for a, v in telemetry.points("radar.events.handled")}
    assert handled == {"processed": 1, "duplicate": 0, "parked": 0, "dead_lettered": 0}
    lag = telemetry.points("radar.consumer.lag")
    assert lag == [({"consumer": ev.consumer_name(), "topic": DISCOVERED.value}, 2)]
    runner.close()
    assert telemetry.points("radar.consumer.lag") == []


def test_the_lag_after_a_restart_starts_at_the_committed_offset(
    ev: EventsEnv, telemetry: Telemetry
) -> None:
    ev.ensure(DISCOVERED)
    for key in ("1", "2", "3"):
        enqueue_commit(ev.core, DISCOVERED, key, {"posting_id": int(key)})
    assert ev.relay().published == 3
    name = ev.consumer_name()
    first = ev.runner(name, (DISCOVERED,), Probe(ev.stem))
    assert drain(first, 3).count(Outcome.PROCESSED) == 3
    first.close()

    second = ev.runner(name, (DISCOVERED,), Probe(ev.stem + "b"))
    deadline = time.monotonic() + 15
    while not telemetry.points("radar.consumer.lag") and time.monotonic() < deadline:
        assert second.step(timeout=0.2) is Outcome.IDLE

    # Everything was handled before the restart: the kept log is not a backlog.
    assert telemetry.points("radar.consumer.lag") == [
        ({"consumer": name, "topic": DISCOVERED.value}, 0)
    ]


def test_the_database_gauges_show_the_backlog_and_the_boards(ev: EventsEnv) -> None:
    with installed(ObsSettings(export_seconds=60.0)) as telemetry:
        _check_database_gauges(ev, telemetry)


def _check_database_gauges(ev: EventsEnv, telemetry: Telemetry) -> None:
    ev.ensure(DISCOVERED)
    enqueue_commit(ev.core, DISCOVERED, "1", {"posting_id": 1})
    enqueue_commit(ev.core, DISCOVERED, "2", {"posting_id": 2})
    with ev.db.owner.begin() as conn:
        conn.execute(text("INSERT INTO core.company (name) VALUES ('Acme')"))
        conn.execute(
            text(
                "INSERT INTO core.ats_board (company_id, ats, token, found_by, status) "
                "SELECT id, 'lever', 'acme', 'test', 'ok' FROM core.company LIMIT 1"
            )
        )

    obs.watch_database(ev.core)

    assert telemetry.points("radar.outbox.backlog") == [({}, 2)]
    boards = {a["status"]: v for a, v in telemetry.points("radar.boards")}
    assert boards["ok"] == 1
    assert boards["pending_review"] == 0
    assert set(boards) == {"pending_review", "ok", "stale", "unhealthy", "paused", "off"}
    assert ev.relay().published == 2
    assert telemetry.points("radar.outbox.backlog") == [({}, 2)]  # read at most once per interval
