import logging

import pytest
from sqlalchemy.orm import Session

from job_radar import cli
from job_radar.db.api import AtsBoard
from tests.conftest import MigratedDb
from tests.scheduler.unit.helpers import add_board


@pytest.fixture(autouse=True)
def database_env(migrated_db: MigratedDb, monkeypatch: pytest.MonkeyPatch) -> None:
    url = migrated_db.core.url.render_as_string(hide_password=False)
    monkeypatch.setenv("RADAR_DB_CORE_URL", url)
    monkeypatch.setenv("RADAR_REDIS_URL", "redis://:secret-pw@127.0.0.1:6379/0")


def test_show_prints_the_timetable_and_the_boards_due_per_queue(
    session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    add_board(session, ats="greenhouse", token="a")
    add_board(session, ats="greenhouse", token="b")
    add_board(session, ats="lever", token="c")
    add_board(session, ats="comeet", token="d")
    assert cli.main(["schedule", "show"]) == 0
    out = capsys.readouterr().out
    assert "fast tier (watchlisted companies): every 30 min" in out
    assert "normal tier: every 6 h" in out
    assert "stale tier: every 24 h" in out
    assert "company sync: daily at 03:00" in out
    assert "checked every 1 h" in out
    assert "due now: 4" in out
    assert "poll.greenhouse: 2" in out
    assert "poll.lever: 1" in out
    assert "comeet boards without a token (not sent): 1" in out
    assert "secret-pw" not in out


def test_show_changes_nothing_and_needs_no_broker(session: Session) -> None:
    board = add_board(session, token="a")
    assert cli.main(["schedule", "show"]) == 0
    session.expire_all()
    row = session.get(AtsBoard, board)
    assert row is not None and row.last_polled_at is None


def test_show_works_without_a_redis_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("RADAR_REDIS_URL")
    assert cli.main(["schedule", "show"]) == 0
    assert "due now: 0" in capsys.readouterr().out


def test_show_does_not_log_a_dispatch(session: Session, caplog: pytest.LogCaptureFixture) -> None:
    add_board(session, token="a")
    with caplog.at_level(logging.INFO):
        cli.main(["schedule", "show"])
    assert "sent" not in caplog.text
