"""Events, run log, transaction and caller errors."""

from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from job_radar.db.api import RunStatus, SourceRun
from job_radar.feeds.api import Ats, is_in_israel
from job_radar.postings.api import PollResponse, record_poll
from tests.postings.acceptance.support import (
    ALL_ATS,
    NOT_MODIFIED,
    NOW,
    Env,
    at,
    edited,
    fixture_body,
    ok,
    parse,
    set_location,
    set_title,
)

pytestmark = pytest.mark.integration

FOUR_FIELDS = {"posting_id", "company_id", "board_id", "source_key"}


# ------------------------------------------------------------------ events


@pytest.mark.parametrize("ats", ALL_ATS)
def test_one_discovered_event_per_new_posting_and_abroad_ones_are_replays(
    env: Env, ats: Ats
) -> None:
    board_id = env.new_board(ats)
    body = fixture_body(ats)
    expected = parse(ats, body)
    israeli = [p.external_id for p in expected if is_in_israel(p.location)]
    abroad = [p.external_id for p in expected if not is_in_israel(p.location)]
    # The fixture must really contain both kinds, or this test proves nothing.
    assert israeli
    assert abroad

    summary = env.poll(board_id, ok(body), NOW)

    sources = env.sources()
    israeli_ids = {sources[e]["posting_id"] for e in israeli}
    abroad_ids = {sources[e]["posting_id"] for e in abroad}
    events = env.events("posting.discovered")
    assert len(events) == len(expected)
    live = {event["key"] for event in events if event["payload"]["replay"] is False}
    quiet = {event["key"] for event in events if event["payload"]["replay"] is True}
    assert live == {str(i) for i in israeli_ids}
    assert quiet == {str(i) for i in abroad_ids}
    assert set(summary.discovered) == israeli_ids
    assert len(summary.discovered) == len(israeli_ids)
    assert isinstance(summary.discovered, tuple)
    assert not abroad_ids & set(summary.discovered)
    company_id = env.board(board_id)["company_id"]
    for event in events:
        payload = event["payload"]
        assert payload["posting_id"] == int(event["key"])
        assert payload["company_id"] == company_id
        assert payload["board_id"] == board_id
        assert payload["source_key"] == ats.value
        assert set(payload) - {"v", "replay"} == FOUR_FIELDS
    # Postings outside Israel are stored, flagged and classified, but not announced live.
    for ext_id in abroad:
        assert env.golden_of(ext_id)["in_israel"] is False
    for ext_id in israeli:
        assert env.golden_of(ext_id)["in_israel"] is True


def test_blank_hebrew_and_us_state_locations(env: Env) -> None:
    hebrew = "תל אביב, ישראל"
    chicago = "Chicago, IL"  # "IL" here is Illinois

    def change(items: list[dict[str, Any]]) -> None:
        set_location(Ats.LEVER, items[0], hebrew)
        set_location(Ats.LEVER, items[1], "")
        set_location(Ats.LEVER, items[2], chicago)

    body = edited(Ats.LEVER, change)
    postings = parse(Ats.LEVER, body)
    assert len(postings) == 3
    assert is_in_israel(postings[0].location)
    assert not is_in_israel(postings[1].location)
    assert not is_in_israel(postings[2].location)
    board_id = env.new_board(Ats.LEVER)

    summary = env.poll(board_id, ok(body), NOW)

    assert summary.new == 3
    assert env.count("core.posting") == 3
    announced = {
        event["key"] for event in env.events("posting.discovered") if not event["payload"]["replay"]
    }
    assert announced == {str(env.golden_of(postings[0].external_id)["id"])}
    assert summary.discovered == (env.golden_of(postings[0].external_id)["id"],)


def test_an_event_is_written_once_even_when_the_posting_changes_later(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    env.poll(board_id, ok(fixture_body(Ats.GREENHOUSE)), at(0))
    announced = env.events("posting.discovered")
    assert announced

    env.poll(
        board_id,
        ok(edited(Ats.GREENHOUSE, lambda items: set_title(Ats.GREENHOUSE, items[0], "New"))),
        at(1),
    )

    assert env.events("posting.discovered") == announced


# ------------------------------------------------------------------ run log

OUTCOMES: list[tuple[PollResponse | None, RunStatus, int | None]] = [
    (None, RunStatus.OK, 200),
    (NOT_MODIFIED, RunStatus.NOT_MODIFIED, 304),
    (PollResponse(403), RunStatus.BLOCKED, 403),
    (PollResponse(429, body=b"slow down"), RunStatus.BLOCKED, 429),
    (PollResponse(500), RunStatus.FAILED, 500),
    (PollResponse(None, error="timeout"), RunStatus.FAILED, None),
    (PollResponse(200, body=b"not json"), RunStatus.FAILED, 200),
]
OUTCOME_IDS = ["ok", "304", "403", "429", "500", "no-answer", "bad-body"]


@pytest.mark.parametrize(("response", "status", "http_status"), OUTCOMES, ids=OUTCOME_IDS)
def test_every_call_writes_one_run_row_and_one_source_run_event(
    env: Env, response: PollResponse | None, status: RunStatus, http_status: int | None
) -> None:
    ats = Ats.GREENHOUSE
    board_id = env.new_board(ats)
    body = fixture_body(ats, clean=True)
    first = env.poll(board_id, ok(body), at(0))  # a baseline run, so counts can be compared
    assert env.count("ops.source_run") == 1
    assert len(env.events("source.run")) == 1

    summary = env.poll(board_id, response if response is not None else ok(body), at(1))

    assert summary.status == status
    runs = env.runs()
    events = env.events("source.run")
    assert len(runs) == 2
    assert len(events) == 2
    assert summary.run_id == runs[1]["id"]
    assert first.run_id == runs[0]["id"]
    run = runs[1]
    assert run["source_key"] == ats.value
    assert run["board_id"] == board_id
    assert run["started_at"] == at(1)
    assert run["finished_at"] == at(1)
    assert run["status"] == status.value
    assert run["http_status"] == http_status
    assert run["requests"] == 1
    assert run["items_new"] == summary.new
    assert run["items_changed"] == summary.changed
    assert run["items_closed"] == summary.closed
    assert run["raw_key"] == summary.raw_key
    if status in (RunStatus.OK, RunStatus.NOT_MODIFIED):
        assert run["error"] is None
    event = events[1]
    assert event["key"] == str(summary.run_id)
    assert event["payload"]["run_id"] == summary.run_id
    assert event["payload"]["board_id"] == board_id
    assert event["payload"]["source_key"] == ats.value
    assert set(event["payload"]) - {"v", "replay"} == {"run_id", "board_id", "source_key"}


def test_summary_counts_match_the_run_row(env: Env) -> None:
    ats = Ats.LEVER
    board_id = env.new_board(ats)
    body = fixture_body(ats, clean=True)
    first = env.poll(board_id, ok(body), at(0))
    changed_body = edited(ats, lambda items: set_title(ats, items[0], "Renamed"))
    second = env.poll(board_id, ok(changed_body), at(1))

    runs = env.runs()
    assert (runs[0]["items_new"], runs[0]["items_changed"], runs[0]["items_closed"]) == (
        first.new,
        0,
        0,
    )
    assert first.new > 0
    assert (runs[1]["items_new"], runs[1]["items_changed"], runs[1]["items_closed"]) == (0, 1, 0)
    assert second.changed == 1


# ------------------------------------------------------------------ transaction


def test_rolling_back_the_callers_transaction_leaves_nothing(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    before = env.board(board_id)

    with Session(env.db.core) as session:
        summary = record_poll(session, env.store, board_id, ok(fixture_body(Ats.GREENHOUSE)), NOW)
        # Flushed, so the ids are usable inside the transaction.
        assert summary.new > 0
        assert summary.discovered
        assert session.get(SourceRun, summary.run_id) is not None
        in_flight = session.execute(text("SELECT count(*) FROM ops.outbox")).scalar_one()
        assert in_flight == summary.new + 1
        session.rollback()

    assert env.row_counts() == {
        "core.posting_source_row": 0,
        "core.posting": 0,
        "ops.source_run": 0,
        "ops.outbox": 0,
    }
    assert env.board(board_id) == before


def test_record_poll_does_not_commit_by_itself(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)

    with Session(env.db.core) as session:
        record_poll(session, env.store, board_id, ok(fixture_body(Ats.GREENHOUSE)), NOW)
        # Another connection sees nothing yet.
        assert env.row_counts()["ops.source_run"] == 0
        assert env.row_counts()["core.posting"] == 0
        session.commit()

    assert env.row_counts()["ops.source_run"] == 1
    assert env.row_counts()["core.posting"] > 0


def test_rolling_back_a_later_poll_keeps_the_earlier_committed_state(env: Env) -> None:
    ats = Ats.GREENHOUSE
    board_id = env.new_board(ats)
    full = fixture_body(ats, clean=True)
    env.poll(board_id, ok(full, 'W/"kept"'), at(0))
    snapshot = env.snapshot()
    counts = env.row_counts()
    board = env.board(board_id)

    with Session(env.db.core) as session:
        record_poll(session, env.store, board_id, ok(b'{"jobs": []}', 'W/"lost"'), at(1))
        record_poll(session, env.store, board_id, ok(b'{"jobs": []}'), at(2))  # closes everything
        session.rollback()

    assert env.snapshot() == snapshot
    assert env.row_counts() == counts
    assert env.board(board_id) == board


def test_a_failed_run_is_rolled_back_too(env: Env) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    before = env.board(board_id)

    with Session(env.db.core) as session:
        record_poll(session, env.store, board_id, PollResponse(500), NOW)
        session.rollback()

    assert env.row_counts()["ops.source_run"] == 0
    assert env.row_counts()["ops.outbox"] == 0
    assert env.board(board_id) == before


# ------------------------------------------------------------------ caller errors


@pytest.mark.parametrize(
    "response",
    [ok(b'{"jobs": []}'), NOT_MODIFIED, PollResponse(500), PollResponse(403)],
    ids=["ok", "304", "500", "403"],
)
def test_unknown_board_raises_lookup_error_and_writes_nothing(
    env: Env, response: PollResponse
) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    counts = env.row_counts()

    with Session(env.db.core) as session:
        with pytest.raises(LookupError):
            record_poll(session, env.store, board_id + 1000, response, NOW)
        session.commit()  # even a commit afterwards must find nothing to write

    assert env.row_counts() == counts
    assert env.raw_keys(Ats.GREENHOUSE) == []


@pytest.mark.parametrize(
    "response",
    [ok(fixture_body(Ats.GREENHOUSE)), NOT_MODIFIED, PollResponse(500), PollResponse(429)],
    ids=["ok", "304", "500", "429"],
)
def test_naive_now_raises_value_error_and_writes_nothing(env: Env, response: PollResponse) -> None:
    board_id = env.new_board(Ats.GREENHOUSE)
    counts = env.row_counts()
    board = env.board(board_id)
    naive = datetime(2026, 12, 8, 10, 0, 0)

    with Session(env.db.core) as session:
        with pytest.raises(ValueError):
            record_poll(session, env.store, board_id, response, naive)
        session.commit()

    assert env.row_counts() == counts
    assert env.board(board_id) == board
    assert env.raw_keys(Ats.GREENHOUSE) == []
