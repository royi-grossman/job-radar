"""The command line: subcommands, output, exit codes. The database is a real test Postgres."""

import json
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from job_radar import cli
from job_radar.cli import main
from job_radar.db.api import BoardStatus
from job_radar.feeds.api import Ats
from tests.poller.acceptance.support import LEVER_HOST, Env, FakeTime, Site, make_client

IDENTITY = {
    "GIT_AUTHOR_NAME": "Test Author",
    "GIT_AUTHOR_EMAIL": "author@example.invalid",
    "GIT_COMMITTER_NAME": "Test Author",
    "GIT_COMMITTER_EMAIL": "author@example.invalid",
}
DB_VARIABLES = ("RADAR_DB_CORE_URL",)


def run_cli(argv: Sequence[str]) -> int:
    """The exit code of ``main(argv)``, whether it returns it or exits through argparse."""
    try:
        return main(list(argv))
    except SystemExit as stop:
        code = stop.code
        return code if isinstance(code, int) else (0 if code is None else 1)


@pytest.fixture
def cli_env(env: Env, site: Site, clock: FakeTime, monkeypatch: pytest.MonkeyPatch) -> Env:
    monkeypatch.setenv("RADAR_DB_CORE_URL", env.core_url)
    monkeypatch.setattr(cli, "_make_client", lambda: make_client(site, clock))
    return env


@pytest.fixture
def no_database(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in DB_VARIABLES:
        monkeypatch.delenv(name, raising=False)


# ---------------------------------------------------------------- boards list


def test_boards_list_shows_the_columns(cli_env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    board_id = cli_env.new_board(
        Ats.GREENHOUSE, "acme", company="Acme Robotics", status=BoardStatus.OK, match_score=100.0
    )
    assert run_cli(["boards", "list"]) == 0
    out = capsys.readouterr().out
    for expected in (str(board_id), "greenhouse", "acme", "Acme Robotics", "ok", "100"):
        assert expected in out


def test_boards_list_filters_by_status(cli_env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    cli_env.new_board(Ats.GREENHOUSE, "okboard", company="Okay Company", status=BoardStatus.OK)
    cli_env.new_board(Ats.GREENHOUSE, "waitboard", company="Waiting Company")
    assert run_cli(["boards", "list", "--status", "pending_review"]) == 0
    out = capsys.readouterr().out
    assert "waitboard" in out
    assert "okboard" not in out


def test_boards_list_filters_by_hiring_system(
    cli_env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    cli_env.new_board(Ats.GREENHOUSE, "ghboard", company="Gh Company")
    cli_env.new_board(Ats.LEVER, "lvboard", company="Lv Company")
    assert run_cli(["boards", "list", "--ats", "lever"]) == 0
    out = capsys.readouterr().out
    assert "lvboard" in out
    assert "ghboard" not in out


def test_boards_list_with_no_boards_is_fine(cli_env: Env) -> None:
    assert run_cli(["boards", "list"]) == 0


# ---------------------------------------------------------------- approve and reject


def test_approve_makes_the_board_ok_and_says_so(
    cli_env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    board_id = cli_env.new_board(Ats.GREENHOUSE, "acme", match_score=71.0)
    assert run_cli(["boards", "approve", str(board_id)]) == 0
    assert cli_env.board(board_id)["status"] == BoardStatus.OK.value
    out = capsys.readouterr().out
    assert str(board_id) in out
    assert "ok" in out


def test_reject_turns_the_board_off_and_says_so(
    cli_env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    board_id = cli_env.new_board(Ats.GREENHOUSE, "acme", match_score=71.0)
    assert run_cli(["boards", "reject", str(board_id)]) == 0
    assert cli_env.board(board_id)["status"] == BoardStatus.OFF.value
    out = capsys.readouterr().out
    assert str(board_id) in out
    assert "off" in out


@pytest.mark.parametrize("command", ["approve", "reject"])
def test_unknown_board_id_exits_with_one_and_changes_nothing(
    cli_env: Env, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    board_id = cli_env.new_board(Ats.GREENHOUSE, "acme")
    before = cli_env.board(board_id)
    assert run_cli(["boards", command, "987654"]) == 1
    captured = capsys.readouterr()
    assert "Traceback" not in captured.out + captured.err
    assert "987654" in captured.out + captured.err
    assert cli_env.board(board_id) == before


def test_board_id_must_be_a_number(cli_env: Env) -> None:
    assert run_cli(["boards", "approve", "not-a-number"]) == 2


def test_approve_then_reject_ends_off(cli_env: Env) -> None:
    board_id = cli_env.new_board(Ats.GREENHOUSE, "acme")
    assert run_cli(["boards", "approve", str(board_id)]) == 0
    assert run_cli(["boards", "reject", str(board_id)]) == 0
    assert cli_env.board(board_id)["status"] == BoardStatus.OFF.value


# ---------------------------------------------------------------- check-boards


def test_check_boards_approves_a_matching_lever_board(
    cli_env: Env, site: Site, capsys: pytest.CaptureFixture[str]
) -> None:
    board_id = cli_env.new_board(Ats.LEVER, "acme-robotics", company="Acme Robotics")
    site.add(f"https://{LEVER_HOST}/v0/postings/acme-robotics", content=b"[]")
    assert run_cli(["check-boards"]) == 0
    assert cli_env.board(board_id)["status"] == BoardStatus.OK.value
    out = capsys.readouterr().out
    assert str(board_id) in out
    assert len(out.strip().splitlines()) >= 2  # one line per board and a total


def test_check_boards_limit(cli_env: Env, site: Site) -> None:
    ids = [
        cli_env.new_board(Ats.LEVER, f"acme-robotics{n}", company="Acme Robotics") for n in range(3)
    ]
    for n in range(3):
        site.add(f"https://{LEVER_HOST}/v0/postings/acme-robotics{n}", content=b"[]")
    assert run_cli(["check-boards", "--limit", "1"]) == 0
    statuses = [cli_env.board(i)["status"] for i in ids]
    assert statuses.count(BoardStatus.OK.value) == 1
    assert statuses[0] == BoardStatus.OK.value


def test_check_boards_with_nothing_pending_prints_a_total(
    cli_env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_cli(["check-boards"]) == 0
    assert capsys.readouterr().out.strip()


def test_check_boards_limit_must_be_a_number(cli_env: Env) -> None:
    assert run_cli(["check-boards", "--limit", "many"]) == 2


# ---------------------------------------------------------------- poll arguments


def test_poll_rejects_an_unknown_hiring_system(cli_env: Env) -> None:
    assert run_cli(["poll", "--ats", "notarealats"]) == 2


def test_poll_rejects_a_board_id_that_is_not_a_number(cli_env: Env) -> None:
    assert run_cli(["poll", "--board", "abc"]) == 2


def test_poll_rejects_a_minimum_interval_that_is_not_a_number(cli_env: Env) -> None:
    assert run_cli(["poll", "--min-interval-minutes", "soon"]) == 2


# ---------------------------------------------------------------- usage and settings errors


def test_no_subcommand_is_a_usage_error() -> None:
    assert run_cli([]) == 2


def test_unknown_subcommand_is_a_usage_error() -> None:
    assert run_cli(["frobnicate"]) == 2


@pytest.mark.parametrize(
    "argv",
    [
        ["boards", "list"],
        ["boards", "approve", "1"],
        ["boards", "reject", "1"],
        ["check-boards"],
        ["poll"],
        ["sync-companies"],
    ],
    ids=["list", "approve", "reject", "check-boards", "poll", "sync-companies"],
)
def test_missing_database_setting_exits_with_two_naming_the_variable(
    no_database: None,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
) -> None:
    for name in ("ENDPOINT", "ACCESS_KEY", "SECRET_KEY", "BUCKET"):
        monkeypatch.setenv(
            f"RADAR_S3_{name}", "http://localhost:1" if name == "ENDPOINT" else "unused"
        )
    assert run_cli(argv) == 2
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert "RADAR_DB_CORE_URL" in combined
    assert "Traceback" not in combined


def test_module_entry_point_reports_missing_settings_without_a_stack_trace(
    tmp_path: Path,
) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("RADAR_")}
    result = subprocess.run(
        [sys.executable, "-m", "job_radar", "boards", "list"],
        env=env,
        cwd=tmp_path,  # no .env there to fill the settings back in
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 2
    assert "RADAR_DB_CORE_URL" in result.stdout + result.stderr
    assert "Traceback" not in result.stdout + result.stderr


def test_module_entry_point_has_help() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "job_radar", "--help"],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0
    for word in ("sync-companies", "check-boards", "poll", "boards"):
        assert word in result.stdout


# ---------------------------------------------------------------- sync-companies


def make_upstream(root: Path, *names: str) -> Path:
    path = root / "upstream"
    (path / "companies").mkdir(parents=True)

    def run_git(*args: str) -> None:
        subprocess.run(
            ["git", *args],
            cwd=path,
            env={**os.environ, **IDENTITY},
            check=True,
            capture_output=True,
        )

    run_git("init", "-q", "-b", "main")
    run_git("config", "core.autocrlf", "false")
    for index, name in enumerate(names, start=1):
        (path / "companies" / f"{index:09d}.json").write_text(
            json.dumps({"name": name}), encoding="utf-8"
        )
    run_git("add", "-A")
    run_git("commit", "-q", "-m", "initial")
    return path


def test_sync_companies_reads_url_and_path_from_the_environment(
    cli_env: Env,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    upstream = make_upstream(tmp_path, "Acme Robotics", "Zenith Labs")
    clone = tmp_path / "clone"
    monkeypatch.setenv("RADAR_TECHMAP_URL", upstream.as_uri())
    monkeypatch.setenv("RADAR_TECHMAP_PATH", str(clone))
    assert run_cli(["sync-companies"]) == 0
    names = {row["name"] for row in cli_env.q("SELECT name FROM core.company")}
    assert names == {"Acme Robotics", "Zenith Labs"}
    assert clone.exists()
    assert capsys.readouterr().out.strip()


def test_sync_companies_path_option_overrides_the_environment(
    cli_env: Env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    upstream = make_upstream(tmp_path, "Acme Robotics")
    chosen = tmp_path / "chosen-clone"
    ignored = tmp_path / "ignored-clone"
    monkeypatch.setenv("RADAR_TECHMAP_URL", upstream.as_uri())
    monkeypatch.setenv("RADAR_TECHMAP_PATH", str(ignored))
    assert run_cli(["sync-companies", "--path", str(chosen)]) == 0
    assert chosen.exists()
    assert not ignored.exists()


def test_sync_companies_failure_is_a_clean_error_not_a_stack_trace(
    cli_env: Env,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("RADAR_TECHMAP_URL", (tmp_path / "does-not-exist").as_uri())
    monkeypatch.setenv("RADAR_TECHMAP_PATH", str(tmp_path / "clone"))
    code = run_cli(["sync-companies"])
    captured = capsys.readouterr()
    assert code == 1
    assert "Traceback" not in captured.out + captured.err
