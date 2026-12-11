"""The committed openapi.json matches the app's schema, and the command prints the same."""

import json
import os
import subprocess
import sys

import pytest

from job_radar.api.app import create_app
from job_radar.settings import ApiSettings, EventSettings
from tests.conftest import ROOT

URL = "postgresql+psycopg://u:p@127.0.0.1:1/none"


def _schema() -> object:
    return create_app(
        ApiSettings(
            db_url=URL,
            cors_origins=("http://localhost:5173",),
            events=EventSettings(),
            sse_ping_seconds=15.0,
        )
    ).openapi()


def test_the_committed_file_equals_the_apps_schema() -> None:
    committed = json.loads((ROOT / "openapi.json").read_text(encoding="utf-8"))
    assert committed == _schema()


def test_the_command_prints_the_same_schema() -> None:
    env = {**os.environ, "RADAR_DB_API_URL": URL}
    done = subprocess.run(
        [sys.executable, "-m", "job_radar.api.openapi"],
        env=env,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    assert json.loads(done.stdout) == _schema()


def test_the_schema_has_stable_snake_case_row_fields() -> None:
    schema = json.loads((ROOT / "openapi.json").read_text(encoding="utf-8"))
    names = {
        field
        for model in schema["components"]["schemas"].values()
        for field in model.get("properties", {})
    }
    assert {"first_seen_at", "watch_reasons", "facts_missing", "next_cursor", "as_of"} <= names
    assert all(n == n.lower() and "-" not in n for n in names)


def test_makefile_and_readme_mention_the_api_commands() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert "\napi:" in makefile
    assert "\nopenapi:" in makefile
    assert "uvicorn" in makefile
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "make api" in readme
    assert "make openapi" in readme


def test_the_factory_builds_the_app_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RADAR_DB_API_URL", URL)
    assert create_app().openapi() == _schema()
