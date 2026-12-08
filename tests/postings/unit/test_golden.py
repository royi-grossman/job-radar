"""Golden postings: created with the source row, kept in step, closed and reopened with it."""

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from job_radar.db.api import Posting
from job_radar.postings.api import PollResponse, record_poll
from job_radar.rawstore.api import LocalRawStore
from tests.postings.unit.helpers import (
    T0,
    fixture_bytes,
    golden_rows,
    job,
    make_board,
    ok,
    source_rows,
)

T1 = T0 + timedelta(hours=1)
T2 = T0 + timedelta(hours=2)
T3 = T0 + timedelta(hours=3)


def test_each_source_row_gets_one_linked_golden_posting(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(
        session, raw_store, board.id, PollResponse(200, fixture_bytes("greenhouse_jobs.json")), T0
    )
    rows = source_rows(session)
    golden = golden_rows(session)
    assert sorted(golden) == ["1001", "1002", "1004"]
    assert len({row.posting_id for row in rows.values()}) == 3
    posting = golden["1001"]
    assert posting.company_id == board.company_id
    assert (posting.title, posting.location) == ("Junior Backend Engineer", "Tel Aviv, Israel")
    assert posting.url == rows["1001"].url
    assert (posting.first_seen_at, posting.last_seen_at, posting.closed_at) == (T0, T0, None)
    assert posting.field_sources == {
        "title": "greenhouse",
        "location": "greenhouse",
        "url": "greenhouse",
        "apply_url": "greenhouse",
        "body_text": "greenhouse",
        "department": "greenhouse",
        "published_at": "greenhouse",
    }


def test_in_israel_follows_the_location(session: Session, raw_store: LocalRawStore) -> None:
    board = make_board(session)
    record_poll(
        session,
        raw_store,
        board.id,
        ok(job(1, location="Tel Aviv, Israel"), job(2, location="London, United Kingdom")),
        T0,
    )
    golden = golden_rows(session)
    assert (golden["1"].in_israel, golden["2"].in_israel) == (True, False)


def test_repeating_a_poll_adds_no_golden_rows_and_moves_last_seen(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T0)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T1)
    assert session.scalar(select(func.count()).select_from(Posting)) == 2
    for posting in golden_rows(session).values():
        assert (posting.first_seen_at, posting.last_seen_at) == (T0, T1)


def test_changed_content_is_copied_to_the_golden_posting(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1, location="Tel Aviv, Israel")), T0)
    record_poll(session, raw_store, board.id, ok(job(1, "Senior", location="London")), T1)
    posting = golden_rows(session)["1"]
    assert (posting.title, posting.location, posting.in_israel) == ("Senior", "London", False)
    assert (posting.first_seen_at, posting.last_seen_at, posting.updated_at) == (T0, T1, T1)


def test_golden_posting_closes_with_its_source_row_and_reopens(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T0)
    record_poll(session, raw_store, board.id, ok(job(1)), T1)
    assert golden_rows(session)["2"].closed_at is None
    record_poll(session, raw_store, board.id, ok(job(1)), T2)
    golden = golden_rows(session)
    assert (golden["2"].closed_at, golden["1"].closed_at) == (T2, None)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T3)
    reopened = golden_rows(session)["2"]
    assert (reopened.closed_at, reopened.first_seen_at, reopened.last_seen_at) == (None, T0, T3)


def test_304_moves_last_seen_only_for_rows_that_were_in_the_last_fetch(
    session: Session, raw_store: LocalRawStore
) -> None:
    board = make_board(session)
    record_poll(session, raw_store, board.id, ok(job(1), job(2)), T0)
    record_poll(session, raw_store, board.id, ok(job(1)), T1)
    record_poll(session, raw_store, board.id, PollResponse(http_status=304), T2)
    golden = golden_rows(session)
    assert golden["1"].last_seen_at == T2
    assert (golden["2"].last_seen_at, golden["2"].closed_at) == (T0, T2)
