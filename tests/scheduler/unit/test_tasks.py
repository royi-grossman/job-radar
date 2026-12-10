import json
import logging
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from job_radar.db.api import Ats, AtsBoard
from job_radar.poller.api import HttpSettings, PoliteClient
from job_radar.rawstore.api import LocalRawStore
from job_radar.scheduler import tasks
from tests.scheduler.unit.helpers import SETTINGS, add_board

BODY = json.dumps({"jobs": []}).encode()


@pytest.fixture
def requests_seen(
    monkeypatch: pytest.MonkeyPatch, session_factory: sessionmaker[Session], tmp_path: Path
) -> Iterator[list[str]]:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, content=BODY)

    client = PoliteClient(
        HttpSettings(min_interval_s=0), transport=httpx.MockTransport(handler), sleep=lambda _: None
    )
    monkeypatch.setattr(tasks, "get_client", lambda: client)
    monkeypatch.setattr(tasks, "get_raw_store", lambda: LocalRawStore(tmp_path / "raw"))
    monkeypatch.setattr(tasks, "get_session_factory", lambda: session_factory)
    monkeypatch.setattr(tasks, "get_settings", lambda: SETTINGS)
    yield seen
    client.close()


def test_poll_board_polls_only_the_named_board(session: Session, requests_seen: list[str]) -> None:
    mine = add_board(session, token="mine")
    add_board(session, token="other")
    tasks.poll_board(mine)
    assert requests_seen == ["/v1/boards/mine/jobs"]


def test_a_second_poll_inside_the_guard_is_skipped(
    session: Session, requests_seen: list[str]
) -> None:
    board = add_board(session, token="mine")
    tasks.poll_board(board)
    tasks.poll_board(board)
    assert len(requests_seen) == 1


def test_an_unexpected_exception_is_logged_once_and_does_not_raise(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> Session:
        raise RuntimeError("database fell over")

    monkeypatch.setattr(tasks, "get_session_factory", broken)
    monkeypatch.setattr(tasks, "get_settings", lambda: SETTINGS)
    monkeypatch.setattr(tasks, "get_client", lambda: None)
    monkeypatch.setattr(tasks, "get_raw_store", lambda: None)
    with caplog.at_level(logging.DEBUG):
        tasks.poll_board(1)
    assert len([r for r in caplog.records if r.levelno >= logging.ERROR]) == 1


def test_check_boards_touches_only_its_hiring_system(
    session: Session, requests_seen: list[str]
) -> None:
    greenhouse = add_board(session, ats="greenhouse", token="acme", status="pending_review")
    lever = add_board(session, ats="lever", token="co-acme", status="pending_review")
    tasks.check_boards("lever")
    session.expire_all()
    assert session.get(AtsBoard, greenhouse).status == "pending_review"  # type: ignore[union-attr]
    assert session.get(AtsBoard, lever).status != "pending_review"  # type: ignore[union-attr]
    assert requests_seen == ["/v0/postings/co-acme"]


def test_dispatch_sends_polls_with_an_explicit_queue(
    session: Session, requests_seen: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    board = add_board(session, ats="lever", token="a")
    sent: list[tuple[list[int], str, float]] = []
    monkeypatch.setattr(
        tasks.poll_board,
        "apply_async",
        lambda args=None, **options: sent.append(
            (list(args or []), options["queue"], options["expires"])
        ),
    )
    tasks.dispatch_due_polls()
    assert sent == [([board], "poll.lever", SETTINGS.dispatch_every.total_seconds())]


def test_send_poll_uses_the_queue_of_the_hiring_system(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[list[int], str, float]] = []
    monkeypatch.setattr(tasks, "get_settings", lambda: SETTINGS)
    monkeypatch.setattr(
        tasks.poll_board,
        "apply_async",
        lambda **kw: sent.append((kw["args"], kw["queue"], kw["expires"])),
    )
    tasks.send_poll(1, Ats.COMEET)
    assert sent == [([1], "poll.comeet", 300.0)]


def test_an_unknown_hiring_system_is_logged_once_and_polls_nothing(
    requests_seen: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        tasks.check_boards("workday")
    assert requests_seen == []
    assert len([r for r in caplog.records if r.levelno >= logging.ERROR]) == 1
