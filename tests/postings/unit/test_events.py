"""posting.discovered and source.run go through the outbox in the poll's transaction."""

from datetime import timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from job_radar.db.api import Outbox, Posting, PostingFacts, PostingSourceRow, SourceRun
from job_radar.postings.api import PollResponse, announce_unclassified, record_poll
from job_radar.rawstore.api import LocalRawStore
from tests.postings.unit.helpers import T0, golden_rows, job, make_board, ok

T1 = T0 + timedelta(hours=1)
T2 = T0 + timedelta(hours=2)
T3 = T0 + timedelta(hours=3)
ISRAEL = "Tel Aviv, Israel"
ABROAD = "London, United Kingdom"


def _events(session: Session, topic: str) -> list[Outbox]:
    session.expire_all()
    stmt = select(Outbox).where(Outbox.topic == topic).order_by(Outbox.id)
    return list(session.scalars(stmt))


def test_discovered_once_per_new_posting_with_the_four_fields_and_abroad_as_a_replay(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    summary = record_poll(
        session,
        raw_store,
        board.id,
        ok(job(1, location=ISRAEL), job(2, location=ABROAD), job(3, location=ISRAEL)),
        T0,
    )
    golden = golden_rows(session)
    expected = (golden["1"].id, golden["3"].id)
    assert summary.discovered == expected
    events = _events(session, "posting.discovered")
    assert [(event.key, event.payload["replay"]) for event in events] == [
        (str(golden["1"].id), False),
        (str(golden["3"].id), False),
        (str(golden["2"].id), True),
    ]
    assert events[0].payload == {
        "v": 1,
        "replay": False,
        "posting_id": golden["1"].id,
        "company_id": board.company_id,
        "board_id": board.id,
        "source_key": "greenhouse",
    }


def test_no_second_event_for_the_same_posting_and_none_for_change_or_reopen(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1, location=ISRAEL)), T0)
    again = record_poll(session, raw_store, board.id, ok(job(1, location=ISRAEL)), T1)
    changed = record_poll(session, raw_store, board.id, ok(job(1, "New", location=ISRAEL)), T2)
    record_poll(session, raw_store, board.id, ok(), T2)
    record_poll(session, raw_store, board.id, ok(), T3)  # closes row 1
    reopened = record_poll(session, raw_store, board.id, ok(job(1, location=ISRAEL)), T3)
    assert (again.discovered, changed.discovered, reopened.discovered) == ((), (), ())
    assert reopened.changed == 1
    assert len(_events(session, "posting.discovered")) == 1


def test_no_event_for_a_stored_row_that_only_now_gets_its_golden_posting(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    session.add(
        PostingSourceRow(
            source_key="greenhouse",
            external_id="1",
            board_id=board.id,
            title="Backend Engineer",
            url="https://boards.example.com/examplelabs/jobs/1",
            payload={},
            first_seen_at=T0,
            last_seen_at=T0,
        )
    )
    session.commit()
    summary = record_poll(
        session, raw_store, board.id, ok(job(1, location=ISRAEL), job(2, location=ISRAEL)), T1
    )
    golden = golden_rows(session)
    assert (summary.new, summary.discovered) == (1, (golden["2"].id,))
    assert golden["1"].first_seen_at == T0  # the golden row exists and is linked
    assert [e.key for e in _events(session, "posting.discovered")] == [str(golden["2"].id)]


def test_unclassified_open_postings_are_announced_as_replays(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    jobs = [job(n, location=ABROAD) for n in (1, 2, 3)]
    record_poll(session, raw_store, board.id, ok(*jobs), T0)
    golden = golden_rows(session)
    session.execute(delete(Outbox))
    golden["2"].closed_at = T1
    session.add(
        PostingFacts(
            posting_id=golden["3"].id,
            role_family="backend",
            seniority="mid",
            method="rules",
            rules_version="rules-1",
            evidence=[],
        )
    )
    session.flush()
    assert announce_unclassified(session) == 1
    [event] = _events(session, "posting.discovered")
    assert event.payload == {
        "v": 1,
        "replay": True,
        "posting_id": golden["1"].id,
        "company_id": board.company_id,
        "board_id": board.id,
        "source_key": "greenhouse",
    }


def test_every_run_writes_one_source_run_event(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    responses = [
        ok(job(1)),
        PollResponse(http_status=304),
        PollResponse(http_status=403),
        PollResponse(http_status=500),
        PollResponse(http_status=200, body=b"nope"),
    ]
    run_ids = [record_poll(session, raw_store, board.id, r, T0).run_id for r in responses]
    events = _events(session, "source.run")
    assert [event.key for event in events] == [str(run_id) for run_id in run_ids]
    assert events[0].payload == {
        "v": 1,
        "replay": False,
        "run_id": run_ids[0],
        "board_id": board.id,
        "source_key": "greenhouse",
    }


def test_rollback_removes_rows_runs_and_events(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1, location=ISRAEL), job(2)), T0)
    session.rollback()
    counts: list[Any] = [
        session.scalar(select(func.count()).select_from(model))
        for model in (PostingSourceRow, Posting, SourceRun, Outbox)
    ]
    assert counts == [0, 0, 0, 0]
