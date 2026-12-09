"""The command line fills unset settings from a ``.env`` file."""

import os
from pathlib import Path

import pytest

from job_radar.cli import load_env_file

NAMES = (
    "RADAR_T_PLAIN",
    "RADAR_T_QUOTED",
    "RADAR_T_EXPORT",
    "RADAR_T_TAB",
    "RADAR_T_EQUALS",
    "RADAR_T_COMMENT",
    "RADAR_T_HASH",
    "RADAR_T_BOM",
    "RADAR_T_CRLF",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unset the test variables in a way monkeypatch undoes, so nothing leaks."""
    for name in NAMES:
        monkeypatch.setenv(name, "x")
        monkeypatch.delenv(name)


@pytest.mark.usefixtures("clean_env")
def test_values_are_loaded_and_quotes_comments_and_blanks_handled(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "# a comment\n"
        "\n"
        "RADAR_T_PLAIN=plain\n"
        'RADAR_T_QUOTED="with spaces # kept"\n'
        "export RADAR_T_EXPORT=exported\n"
        "export\tRADAR_T_TAB=tabbed\n"
        "RADAR_T_EQUALS=postgresql://u:p@h/db?a=b\n"
        "RADAR_T_COMMENT=value # a note\n"
        "RADAR_T_HASH=pass#word\n"
        "not a setting\n",
        encoding="utf-8",
    )
    load_env_file(env)
    assert os.environ["RADAR_T_PLAIN"] == "plain"
    assert os.environ["RADAR_T_QUOTED"] == "with spaces # kept"
    assert os.environ["RADAR_T_EXPORT"] == "exported"
    assert os.environ["RADAR_T_TAB"] == "tabbed"
    assert os.environ["RADAR_T_EQUALS"] == "postgresql://u:p@h/db?a=b"
    assert os.environ["RADAR_T_COMMENT"] == "value"
    assert os.environ["RADAR_T_HASH"] == "pass#word"


@pytest.mark.usefixtures("clean_env")
def test_a_byte_order_mark_and_windows_line_ends_are_fine(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_bytes(b"\xef\xbb\xbfRADAR_T_BOM=first\r\nRADAR_T_CRLF=second\r\n")
    load_env_file(env)
    assert os.environ["RADAR_T_BOM"] == "first"
    assert os.environ["RADAR_T_CRLF"] == "second"


def test_a_variable_already_set_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RADAR_T_SET", "from the environment")
    env = tmp_path / ".env"
    env.write_text("RADAR_T_SET=from the file\n", encoding="utf-8")
    load_env_file(env)
    assert os.environ["RADAR_T_SET"] == "from the environment"


def test_a_missing_file_changes_nothing(tmp_path: Path) -> None:
    before = dict(os.environ)
    load_env_file(tmp_path / "absent.env")
    assert dict(os.environ) == before


def test_a_file_that_cannot_be_read_is_skipped(tmp_path: Path) -> None:
    folder = tmp_path / ".env"
    folder.mkdir()
    before = dict(os.environ)
    load_env_file(folder)
    assert dict(os.environ) == before
