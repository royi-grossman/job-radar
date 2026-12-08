import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from job_radar.db.api import AtsBoard, PostingSourceRow, SourceRun
from job_radar.feeds.api import Ats
from job_radar.poller.api import PollRunSummary, poll_boards
from job_radar.rawstore.api import LocalRawStore
from tests.poller.unit.helpers import add_board, make_client

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def job(job_id: int, title: str = "Backend Engineer") -> dict[str, object]:
    return {
        "id": job_id,
        "title": title,
        "location": {"name": "Tel Aviv, Israel"},
        "absolute_url": f"https://boards.example.com/acme/jobs/{job_id}",
        "content": "&lt;p&gt;Build things&lt;/p&gt;",
        "updated_at": "2026-11-13T09:46:21-05:00",
    }


def jobs_body(*jobs: dict[str, object]) -> bytes:
    return json.dumps({"jobs": list(jobs)}).encode()


Handler = Callable[[httpx.Request], httpx.Response | None]


class Run:
    """Everything a poll run needs, with the requests it made."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        raw_store: LocalRawStore,
        handler: Handler | None = None,
    ) -> None:
        self.requests: list[httpx.Request] = []
        self.session_factory = session_factory
        self.raw_store = raw_store
        self.now = T0
        self._handler = handler
        self.client = make_client(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self._handler is not None:
            response = self._handler(request)
            if response is not None:
                return response
        return httpx.Response(200, content=jobs_body(job(1)), headers={"ETag": '"v1"'})

    def poll(self, **kwargs: object) -> PollRunSummary:
        kwargs.setdefault("min_interval", timedelta(0))
        return poll_boards(
            self.session_factory,
            self.client,
            self.raw_store,
            lambda: self.now,
            **kwargs,  # type: ignore[arg-type]
        )


@pytest.fixture
def run(session_factory: sessionmaker[Session], raw_store: LocalRawStore) -> Run:
    return Run(session_factory, raw_store)


def reload(session: Session, board: AtsBoard) -> AtsBoard:
    session.expire_all()
    return session.get(AtsBoard, board.id)  # type: ignore[return-value]


def test_postings_are_saved_and_the_run_is_counted(session: Session, run: Run) -> None:
    add_board(session, status="ok")
    summary = run.poll()
    assert (summary.polled, summary.ok, summary.new, summary.failed) == (1, 1, 1, 0)
    assert session.scalar(select(func.count()).select_from(PostingSourceRow)) == 1
    assert session.scalar(select(func.count()).select_from(SourceRun)) == 1


def test_etag_is_stored_and_sent_on_the_next_poll(session: Session, run: Run) -> None:
    board = add_board(session, status="ok")
    run.poll()
    assert reload(session, board).etag == '"v1"'
    run.poll()
    assert run.requests[0].headers.get("if-none-match") is None
    assert run.requests[1].headers["if-none-match"] == '"v1"'


def test_not_modified_is_counted_and_keeps_the_postings(
    session: Session, session_factory: sessionmaker[Session], raw_store: LocalRawStore
) -> None:
    board = add_board(session, status="ok")
    state = {"second": False}

    def handler(request: httpx.Request) -> httpx.Response | None:
        if state["second"]:
            return httpx.Response(304)
        return None

    run = Run(session_factory, raw_store, handler)
    run.poll()
    state["second"] = True
    summary = run.poll()
    assert (summary.not_modified, summary.ok, summary.closed) == (1, 0, 0)
    reload(session, board)
    assert session.scalar(select(PostingSourceRow.closed_at)) is None


def test_only_ok_stale_and_unhealthy_boards_are_polled(session: Session, run: Run) -> None:
    polled = [
        add_board(session, token=f"b-{status}", status=status)
        for status in ("ok", "stale", "unhealthy")
    ]
    for status in ("pending_review", "paused", "off"):
        add_board(session, token=f"b-{status}", status=status)
    summary = run.poll()
    assert summary.polled == 3
    assert len(run.requests) == len(polled)


def test_recently_polled_boards_are_skipped(session: Session, run: Run) -> None:
    add_board(session, token="fresh", status="ok")
    add_board(session, token="old", status="ok")
    for token, age in (("fresh", 5), ("old", 30)):
        session.execute(
            update(AtsBoard)
            .where(AtsBoard.token == token)
            .values(last_polled_at=T0 - timedelta(minutes=age))
        )
    session.commit()
    summary = run.poll(min_interval=timedelta(minutes=10))
    assert (summary.polled, summary.skipped_recent) == (1, 1)
    assert "/old/" in str(run.requests[0].url)


def test_ats_and_board_filters(session: Session, run: Run) -> None:
    gh = add_board(session, "greenhouse", "acme", status="ok")
    lv = add_board(session, "lever", "acme", status="ok")
    run.poll(ats=Ats.LEVER)
    assert [r.url.host for r in run.requests] == ["api.lever.co"]
    run.requests.clear()
    run.poll(board_ids=[gh.id, lv.id + 100])
    assert [r.url.host for r in run.requests] == ["boards-api.greenhouse.io"]


def test_an_explicit_board_that_cannot_be_polled_is_skipped_with_a_warning(
    session: Session, run: Run, caplog: pytest.LogCaptureFixture
) -> None:
    board = add_board(session, status="paused")
    with caplog.at_level(logging.WARNING):
        summary = run.poll(board_ids=[board.id])
    assert summary.polled == 0
    assert run.requests == []
    assert "paused" in caplog.text


def test_boards_are_polled_by_host_then_by_id(session: Session, run: Run) -> None:
    ids = {
        "lv1": add_board(session, "lever", "a1", status="ok").id,
        "gh1": add_board(session, "greenhouse", "a2", status="ok").id,
        "lv2": add_board(session, "lever", "a3", status="ok").id,
        "gh2": add_board(session, "greenhouse", "a4", status="ok").id,
    }
    run.poll()
    order = [r.url.path.split("/")[-1].split("?")[0] for r in run.requests]
    assert order == ["a1", "a3", "jobs", "jobs"]
    hosts = [r.url.host for r in run.requests]
    assert hosts == ["api.lever.co"] * 2 + ["boards-api.greenhouse.io"] * 2
    assert ids["lv1"] < ids["lv2"]


def test_limit_takes_the_lowest_ids(session: Session, run: Run) -> None:
    boards = [add_board(session, token=f"a{i}", status="ok") for i in range(3)]
    summary = run.poll(limit=2)
    assert summary.polled == 2
    assert [r.url.path.split("/")[-2] for r in run.requests] == [boards[0].token, boards[1].token]


def test_a_board_that_raises_does_not_stop_the_run(
    session: Session, session_factory: sessionmaker[Session], raw_store: LocalRawStore
) -> None:
    add_board(session, token="bad", status="ok")
    good = add_board(session, token="good", status="ok")

    def handler(request: httpx.Request) -> httpx.Response | None:
        if "/bad/" in request.url.path:
            raise ValueError("boom")
        return None

    run = Run(session_factory, raw_store, handler)
    summary = run.poll()
    assert (summary.polled, summary.ok, summary.failed) == (2, 1, 1)
    session.expire_all()
    assert session.scalar(select(PostingSourceRow.board_id)) == good.id


def test_network_failure_is_recorded_as_a_failed_run(
    session: Session, session_factory: sessionmaker[Session], raw_store: LocalRawStore
) -> None:
    board = add_board(session, status="ok")

    def handler(request: httpx.Request) -> httpx.Response | None:
        raise httpx.ConnectError("down", request=request)

    summary = Run(session_factory, raw_store, handler).poll()
    assert (summary.failed, summary.ok) == (1, 0)
    assert reload(session, board).consecutive_failures == 1


@pytest.mark.parametrize("code", [403, 429])
def test_a_refusal_is_counted_as_blocked_and_pauses_the_board(
    session: Session, session_factory: sessionmaker[Session], raw_store: LocalRawStore, code: int
) -> None:
    board = add_board(session, status="ok")
    run = Run(session_factory, raw_store, lambda request: httpx.Response(code))
    summary = run.poll()
    assert (summary.blocked, summary.failed) == (1, 0)
    assert reload(session, board).status == "paused"


def test_comeet_board_without_a_token_is_not_fetched(
    session: Session, run: Run, caplog: pytest.LogCaptureFixture
) -> None:
    add_board(session, "comeet", "acme/1.2", status="ok", extra={"slug": "acme", "uid": "1.2"})
    with caplog.at_level(logging.WARNING):
        summary = run.poll()
    assert (summary.polled, summary.failed) == (0, 1)
    assert run.requests == []
    assert "check-boards" in caplog.text


def test_comeet_board_with_a_token_is_fetched_and_the_token_is_never_logged(
    session: Session,
    session_factory: sessionmaker[Session],
    raw_store: LocalRawStore,
    caplog: pytest.LogCaptureFixture,
) -> None:
    add_board(
        session,
        "comeet",
        "acme/1.2",
        status="ok",
        extra={"slug": "acme", "uid": "1.2", "api_token": "secret-token"},
    )

    def handler(request: httpx.Request) -> httpx.Response | None:
        return httpx.Response(500)

    run = Run(session_factory, raw_store, handler)
    with caplog.at_level(logging.DEBUG):
        summary = run.poll()
    assert summary.failed == 1
    assert run.requests[0].url.params["token"] == "secret-token"
    assert "secret-token" not in caplog.text


def test_each_board_result_is_reported_as_it_finishes(
    session: Session, session_factory: sessionmaker[Session], raw_store: LocalRawStore
) -> None:
    good = add_board(session, token="good", status="ok")
    bad = add_board(session, "comeet", "a/1", status="ok", extra={"slug": "a", "uid": "1"})
    seen: list[tuple[int, str | None]] = []
    run = Run(session_factory, raw_store)
    poll_boards(
        session_factory,
        run.client,
        raw_store,
        lambda: T0,
        min_interval=timedelta(0),
        on_result=lambda board_id, summary: seen.append(
            (board_id, summary.status.value if summary else None)
        ),
    )
    assert sorted(seen) == [(good.id, "ok"), (bad.id, None)]


def test_host_groups_run_in_order_of_their_lowest_board_id(session: Session, run: Run) -> None:
    add_board(
        session,
        "comeet",
        "acme/1.2",
        status="ok",
        extra={"slug": "acme", "uid": "1.2", "api_token": "tk"},
    )
    add_board(session, "lever", "acme", status="ok")
    run.poll()
    assert [r.url.host for r in run.requests] == ["www.comeet.com", "api.lever.co"]


def test_a_board_switched_off_during_the_run_is_skipped_and_not_counted(
    session: Session,
    session_factory: sessionmaker[Session],
    raw_store: LocalRawStore,
    caplog: pytest.LogCaptureFixture,
) -> None:
    add_board(session, token="first", status="ok")
    second = add_board(session, token="second", status="ok")

    def handler(request: httpx.Request) -> httpx.Response | None:
        session.execute(update(AtsBoard).where(AtsBoard.id == second.id).values(status="off"))
        session.commit()
        return None

    run = Run(session_factory, raw_store, handler)
    with caplog.at_level(logging.WARNING):
        summary = run.poll()
    assert (summary.polled, summary.ok, summary.failed) == (1, 1, 0)
    assert len(run.requests) == 1
    assert "now off" in caplog.text
