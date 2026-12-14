"""``job-radar classify-llm``: configuration, offline modes, counts and secrecy of the key."""

import json
import logging
from pathlib import Path

import httpx
import pytest

from job_radar import cli
from tests.classify.acceptance.consumer_support import facts_row, facts_rows
from tests.classify.acceptance.llm.support import (
    answer,
    chat_response,
    make_undecided,
    senior_answer,
)
from tests.conftest import MigratedDb

pytestmark = pytest.mark.integration

KEY = "sk-test-cli-9f8e7d6c5b4a-secret"
CV_MARKER = "Zanzibar-CV-marker-4711"


@pytest.fixture(autouse=True)
def database_env(migrated_db: MigratedDb, monkeypatch: pytest.MonkeyPatch) -> None:
    url = migrated_db.core.url.render_as_string(hide_password=False)
    monkeypatch.setenv("RADAR_DB_CORE_URL", url)
    for name in ("RADAR_LLM_BASE_URL", "RADAR_LLM_MODEL", "RADAR_LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def requests_seen(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """Every HTTP request the command makes, answered by a fake provider."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return chat_response(senior_answer())

    mock = httpx.MockTransport(handler)
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request", lambda self, req: mock.handle_request(req)
    )
    return seen


def configure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RADAR_LLM_BASE_URL", "https://llm.provider-example.test/v1")
    monkeypatch.setenv("RADAR_LLM_MODEL", "cli-model-3")
    monkeypatch.setenv("RADAR_LLM_API_KEY", KEY)


def run(argv: list[str]) -> int:
    try:
        return cli.main(["classify-llm", *argv])
    except SystemExit as stop:
        return int(stop.code or 0)


def test_without_any_configuration_it_exits_2_says_what_is_missing_and_sends_nothing(
    migrated_db: MigratedDb,
    requests_seen: list[httpx.Request],
    capsys: pytest.CaptureFixture[str],
) -> None:
    pid = make_undecided(migrated_db)
    before = facts_row(migrated_db.core, pid)
    assert run([]) == 2
    err = capsys.readouterr().err
    assert "RADAR_LLM" in err
    assert "Traceback" not in err
    assert requests_seen == []
    assert facts_row(migrated_db.core, pid) == before


def test_a_configured_run_prints_the_counts_saves_the_facts_and_never_shows_the_key(
    migrated_db: MigratedDb,
    requests_seen: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
) -> None:
    cv = tmp_path / "cv.txt"
    cv.write_text(f"{CV_MARKER} backend developer", encoding="utf-8")
    monkeypatch.setenv("RADAR_CV_PATH", str(cv))
    configure(monkeypatch)
    caplog.set_level(logging.DEBUG)
    pid = make_undecided(migrated_db)
    assert run([]) == 0
    shown = capsys.readouterr()
    out = (shown.out + shown.err).lower()
    for word in ("decided", "undecided", "rejected", "failed"):
        assert word in out
    assert KEY not in shown.out + shown.err + caplog.text
    row = facts_row(migrated_db.core, pid)
    assert (row["method"], row["rules_version"]) == ("llm", "cli-model-3/llm-1")
    (request,) = requests_seen
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert CV_MARKER not in request.content.decode()
    assert json.loads(request.content)["model"] == "cli-model-3"


def test_limit_is_passed_through(
    migrated_db: MigratedDb,
    requests_seen: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure(monkeypatch)
    for i in range(3):
        make_undecided(migrated_db, body=f"You will own the platform. Team {i}.")
    assert run(["--limit", "1"]) == 0
    assert len(requests_seen) == 1


def test_a_refused_key_ends_the_run_with_a_failure_code_and_no_key_in_the_output(
    migrated_db: MigratedDb,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure(monkeypatch)
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(401, text=f"bad key {KEY}")

    mock = httpx.MockTransport(handler)
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request", lambda self, req: mock.handle_request(req)
    )
    for i in range(3):
        make_undecided(migrated_db, body=f"You will own the platform. Team {i}.")
    assert run([]) != 0
    shown = capsys.readouterr()
    assert KEY not in shown.out + shown.err
    assert len(calls) == 1


def test_export_and_import_work_without_a_key_and_without_the_network(
    migrated_db: MigratedDb,
    requests_seen: list[httpx.Request],
    tmp_path: Path,
) -> None:
    pid = make_undecided(migrated_db)
    prompts = tmp_path / "prompts.jsonl"
    assert run(["--export", str(prompts)]) == 0
    (line,) = [json.loads(x) for x in prompts.read_text(encoding="utf-8").splitlines()]
    answers = tmp_path / "answers.jsonl"
    answers.write_text(
        json.dumps(
            {
                "posting_id": line["posting_id"],
                "input_hash": line["input_hash"],
                "answer": senior_answer(),
            }
        )
        + "\n",
        encoding="utf-8",
    )
    assert run(["--import", str(answers), "--model", "imported-model-2"]) == 0
    row = facts_row(migrated_db.core, pid)
    assert (row["method"], row["rules_version"]) == ("llm", "imported-model-2/llm-1")
    assert requests_seen == []


def test_import_without_a_model_name_is_refused_and_changes_nothing(
    migrated_db: MigratedDb, tmp_path: Path
) -> None:
    pid = make_undecided(migrated_db)
    before = facts_rows(migrated_db.core)
    answers = tmp_path / "answers.jsonl"
    answers.write_text(
        json.dumps({"posting_id": pid, "input_hash": "x", "answer": answer(seniority="senior")})
        + "\n",
        encoding="utf-8",
    )
    assert run(["--import", str(answers)]) == 2
    assert facts_rows(migrated_db.core) == before
