"""The command line fills unset settings from a ``.env`` file."""

import os
from pathlib import Path

import pytest

from job_radar.cli import load_env_file


def test_values_are_loaded_and_quotes_comments_and_blanks_handled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("RADAR_T_PLAIN", "RADAR_T_QUOTED", "RADAR_T_EXPORT", "RADAR_T_EQUALS"):
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    env.write_text(
        "# a comment\n"
        "\n"
        "RADAR_T_PLAIN=plain\n"
        'RADAR_T_QUOTED="with spaces"\n'
        "export RADAR_T_EXPORT=exported\n"
        "RADAR_T_EQUALS=postgresql://u:p@h/db?a=b\n"
        "not a setting\n",
        encoding="utf-8",
    )
    load_env_file(env)
    assert os.environ["RADAR_T_PLAIN"] == "plain"
    assert os.environ["RADAR_T_QUOTED"] == "with spaces"
    assert os.environ["RADAR_T_EXPORT"] == "exported"
    assert os.environ["RADAR_T_EQUALS"] == "postgresql://u:p@h/db?a=b"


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
