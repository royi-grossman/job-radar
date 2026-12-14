"""``job-radar embed`` exit codes and messages."""

from pathlib import Path

import pytest

from job_radar import cli
from tests.conftest import MigratedDb
from tests.embed.support import count

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def database_env(migrated_db: MigratedDb, monkeypatch: pytest.MonkeyPatch) -> None:
    url = migrated_db.core.url.render_as_string(hide_password=False)
    monkeypatch.setenv("RADAR_DB_CORE_URL", url)


def test_an_unset_cv_path_exits_with_2_and_names_the_variable(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    migrated_db: MigratedDb,
) -> None:
    monkeypatch.delenv("RADAR_CV_PATH", raising=False)
    assert cli.main(["embed"]) == 2
    err = capsys.readouterr().err
    assert "RADAR_CV_PATH" in err
    assert "Traceback" not in err
    assert count(migrated_db.owner, "profile_embedding") == 0


def test_a_missing_cv_file_exits_with_2_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    migrated_db: MigratedDb,
) -> None:
    monkeypatch.setenv("RADAR_CV_PATH", str(tmp_path / "no-such-cv.tex"))
    assert cli.main(["embed"]) == 2
    err = capsys.readouterr().err
    assert "Traceback" not in err
    assert "no-such-cv" in err or "CV" in err
    assert count(migrated_db.owner, "profile_embedding") == 0
    assert count(migrated_db.owner, "posting_embedding") == 0


def test_without_the_model_files_embed_says_how_to_get_them(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    cv = tmp_path / "cv.txt"
    cv.write_text("Backend developer with Python and PostgreSQL experience.\n", encoding="utf-8")
    monkeypatch.setenv("RADAR_CV_PATH", str(cv))
    monkeypatch.chdir(tmp_path)  # a folder without var/models
    code = cli.main(["embed"])
    err = capsys.readouterr().err
    if code == 0:
        pytest.skip("the model files are installed where this run looks for them")
    assert code != 0
    assert "--download" in err
    assert "Traceback" not in err
    assert "Backend developer with Python" not in err


def test_embed_is_listed_in_the_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--help"]) == 0
    assert "embed" in capsys.readouterr().out
