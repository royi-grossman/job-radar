from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from job_radar import cli
from job_radar.db.api import AtsBoard, Company
from job_radar.poller.api import PoliteClient
from job_radar.rawstore.api import LocalRawStore
from tests.companies.unit.gitrepo import FakeTechmap
from tests.conftest import MigratedDb
from tests.poller.unit.helpers import add_board, make_client


@pytest.fixture(autouse=True)
def database_env(migrated_db: MigratedDb, monkeypatch: pytest.MonkeyPatch) -> None:
    url = migrated_db.core.url.render_as_string(hide_password=False)
    monkeypatch.setenv("RADAR_DB_CORE_URL", url)


def fake_network(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, body: bytes = b'{"jobs": []}'
) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=body)

    monkeypatch.setattr(cli, "_make_client", lambda: make_client(handler))
    monkeypatch.setattr(cli, "_make_raw_store", lambda: LocalRawStore(tmp_path / "raw"))
    return seen


def test_missing_command_and_bad_options_exit_with_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([]) == 2
    assert cli.main(["poll", "--ats", "nope"]) == 2
    assert cli.main(["boards", "approve", "x"]) == 2
    assert cli.main(["--help"]) == 0
    assert "usage" in capsys.readouterr().err.lower()


def test_missing_database_setting_is_named_and_exits_with_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("RADAR_DB_CORE_URL")
    assert cli.main(["boards", "list"]) == 2
    err = capsys.readouterr().err
    assert "RADAR_DB_CORE_URL" in err
    assert "Traceback" not in err


def test_poll_without_storage_settings_exits_with_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in (
        "RADAR_S3_ENDPOINT",
        "RADAR_S3_ACCESS_KEY",
        "RADAR_S3_SECRET_KEY",
        "RADAR_S3_BUCKET",
    ):
        monkeypatch.delenv(name, raising=False)
    assert cli.main(["poll"]) == 2
    assert "RADAR_S3_ENDPOINT" in capsys.readouterr().err


def test_boards_list_shows_boards_and_filters(
    session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    add_board(session, "greenhouse", "acme", status="ok", company="Acme Labs", match_score=95)
    add_board(session, "lever", "zed", status="off", company="Zed Corp")
    assert cli.main(["boards", "list"]) == 0
    out = capsys.readouterr().out
    assert "greenhouse\tacme\tAcme Labs\tok\t95" in out
    assert "lever\tzed\tZed Corp\toff\t-" in out
    assert cli.main(["boards", "list", "--status", "ok"]) == 0
    out = capsys.readouterr().out
    assert "Acme Labs" in out
    assert "Zed Corp" not in out
    assert cli.main(["boards", "list", "--ats", "lever"]) == 0
    out = capsys.readouterr().out
    assert "Zed Corp" in out
    assert "Acme Labs" not in out


def test_approve_and_reject_change_the_status(
    session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    first = add_board(session, token="one")
    second = add_board(session, token="two")
    assert cli.main(["boards", "approve", str(first.id)]) == 0
    assert "pending_review -> ok" in capsys.readouterr().out
    assert cli.main(["boards", "reject", str(second.id)]) == 0
    assert "pending_review -> off" in capsys.readouterr().out
    session.expire_all()
    statuses = {b.token: b.status for b in session.scalars(select(AtsBoard))}
    assert statuses == {"one": "ok", "two": "off"}


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_unknown_board_id_exits_with_1(action: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["boards", action, "999"]) == 1
    assert "unknown board id 999" in capsys.readouterr().err


def test_check_boards_prints_a_line_per_board_and_a_total(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    board = add_board(session, "lever", "acme-labs")
    fake_network(monkeypatch, tmp_path)
    assert cli.main(["check-boards", "--limit", "5"]) == 0
    out = capsys.readouterr().out
    assert f"board {board.id}: approved" in out
    assert "checked 1 boards" in out
    session.expire_all()
    assert session.get(AtsBoard, board.id).status == "ok"  # type: ignore[union-attr]


def test_poll_prints_a_line_per_board_and_a_total(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    board = add_board(session, status="ok")
    pending = add_board(session, token="waiting")
    seen = fake_network(monkeypatch, tmp_path)
    assert cli.main(["poll", "--ats", "greenhouse", "--limit", "3"]) == 0
    out = capsys.readouterr().out
    assert f"board {board.id}: ok" in out
    assert f"board {pending.id}" not in out
    assert "poll: polled=1 " in out
    assert len(seen) == 1


def test_poll_board_option_and_min_interval(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    one = add_board(session, token="one", status="ok")
    add_board(session, token="two", status="ok")
    seen = fake_network(monkeypatch, tmp_path)
    assert cli.main(["poll", "--board", str(one.id), "--min-interval-minutes", "5"]) == 0
    assert len(seen) == 1
    capsys.readouterr()
    assert cli.main(["poll", "--board", str(one.id), "--min-interval-minutes", "5"]) == 0
    assert "skipped_recent=1" in capsys.readouterr().out
    assert len(seen) == 1


def test_sync_companies_uses_the_url_and_path_settings(
    session: Session,
    upstream: FakeTechmap,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    upstream.write("000000001", greenhouseId="acmegh")
    upstream.commit()
    monkeypatch.setenv("RADAR_TECHMAP_URL", upstream.url)
    monkeypatch.setenv("RADAR_TECHMAP_PATH", str(tmp_path / "from-env"))
    assert cli.main(["sync-companies", "--path", str(tmp_path / "clone")]) == 0
    assert "sync-companies: " in capsys.readouterr().out
    assert (tmp_path / "clone" / "companies" / "000000001.json").exists()
    assert session.scalars(select(Company.name)).all() == ["Company 000000001"]


def test_sync_failure_exits_with_1_and_no_stack_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("RADAR_TECHMAP_URL", (tmp_path / "missing").as_uri())
    assert cli.main(["sync-companies", "--path", str(tmp_path / "clone")]) == 1
    err = capsys.readouterr().err
    assert "sync failed" in err
    assert "Traceback" not in err


def test_the_default_client_is_a_polite_client() -> None:
    with cli._make_client() as client:
        assert isinstance(client, PoliteClient)


def test_poll_exits_with_1_when_every_fetched_board_failed(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    add_board(session, token="one", status="ok")
    monkeypatch.setattr(
        cli, "_make_client", lambda: make_client(lambda request: httpx.Response(500))
    )
    monkeypatch.setattr(cli, "_make_raw_store", lambda: LocalRawStore(tmp_path / "raw"))
    assert cli.main(["poll"]) == 1
    assert "failed=1" in capsys.readouterr().out


def test_poll_exits_with_0_when_some_boards_worked(
    session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    add_board(session, token="one", status="ok")
    fake_network(monkeypatch, tmp_path)
    assert cli.main(["poll"]) == 0


def test_poll_with_nothing_to_poll_exits_with_0(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_network(monkeypatch, tmp_path)
    assert cli.main(["poll"]) == 0


def test_an_unusable_storage_setting_exits_with_2_and_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("RADAR_S3_ENDPOINT", "unused")
    monkeypatch.setenv("RADAR_S3_ACCESS_KEY", "a")
    monkeypatch.setenv("RADAR_S3_SECRET_KEY", "b")
    monkeypatch.setenv("RADAR_S3_BUCKET", "c")
    assert cli.main(["poll"]) == 2
    err = capsys.readouterr().err
    assert "cannot set up the raw store" in err
    assert "Traceback" not in err


def test_an_invalid_url_exits_with_2_and_no_stack_trace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*args: object) -> None:
        raise httpx.InvalidURL("bad")

    fake_network(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "_run_poll", broken)
    assert cli.main(["poll"]) == 2
    err = capsys.readouterr().err
    assert "invalid" in err
    assert "Traceback" not in err
