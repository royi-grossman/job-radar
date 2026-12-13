"""Re-reading stored company payloads to repair golden fields."""

import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from job_radar import cli
from job_radar.companies.api import (
    CompanyRebuildSummary,
    SyncAlreadyRunning,
    TechmapRepo,
    TechmapSyncError,
    rebuild_companies,
)
from job_radar.companies.sync import LOCK_ID
from tests.companies.acceptance.support import Env, Upstream, at, number

pytestmark = pytest.mark.integration

CATEGORIES = {"1": "AI/ML", "2": "Cyber Security"}
NUMBERS = tuple(number(i) for i in range(1, 6))


def body(num: str, **overrides: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "name": f"Company {num}",
        "categoryId": 2,
        "size": "s",
        "websiteUrl": f"https://www.c{num}.example.com/",
        "greenhouseId": f"gh{num}",
        "isActive": True,
    }
    return fields | overrides


def seed(env: Env, upstream: Upstream, nums: tuple[str, ...] = NUMBERS) -> None:
    upstream.put_raw("categories.json", json.dumps(CATEGORIES).encode())
    for num in nums:
        upstream.put(num, body(num))
    upstream.commit()
    env.sync(at(0))


def blank_fields(env: Env) -> None:
    """Leave the rows as an earlier reading left them: no domain, no sector."""
    with env.db.owner.begin() as conn:
        conn.execute(
            text(
                "UPDATE core.company SET domain = NULL, category = NULL, "
                "field_sources = field_sources - 'domain' - 'category'"
            )
        )


def rebuild(env: Env, repo: TechmapRepo | None = None, **kwargs: Any) -> CompanyRebuildSummary:
    with Session(env.db.core) as session:
        summary = rebuild_companies(session, repo or env.repo(), at(5), **kwargs)
        session.rollback()  # the rebuild commits by itself
    return summary


def counts(env: Env) -> tuple[int, int]:
    return env.count("core.company_change"), env.count("ops.outbox")


def test_rebuild_fills_domain_and_sector_without_changes_or_events(
    env: Env, upstream: Upstream
) -> None:
    seed(env, upstream)
    blank_fields(env)
    before = counts(env)
    boards = env.boards()

    summary = rebuild(env)

    assert summary == CompanyRebuildSummary(checked=5, updated=5, invalid=0)
    for num in NUMBERS:
        row = env.company(num)
        assert row["domain"] == f"c{num}.example.com"
        assert row["category"] == "Cyber Security"
        assert row["field_sources"]["domain"] == "techmap"
        assert row["field_sources"]["category"] == "techmap"
    assert counts(env) == before
    assert env.boards() == boards


def test_second_rebuild_updates_nothing(env: Env, upstream: Upstream) -> None:
    seed(env, upstream)
    blank_fields(env)
    rebuild(env)
    before = env.snapshot()

    summary = rebuild(env)

    assert summary == CompanyRebuildSummary(checked=5, updated=0, invalid=0)
    assert env.snapshot() == before


def test_rebuild_reads_only_the_current_version_of_each_file(env: Env, upstream: Upstream) -> None:
    seed(env, upstream, NUMBERS[:1])
    num = NUMBERS[0]
    upstream.put(num, body(num, websiteUrl="https://new.example.org", categoryId=1))
    upstream.commit()
    env.sync(at(1))
    blank_fields(env)

    summary = rebuild(env)

    assert summary.checked == 1
    assert env.company(num)["domain"] == "new.example.org"
    assert env.company(num)["category"] == "AI/ML"


def test_rebuild_works_in_batches_that_each_commit(env: Env, upstream: Upstream) -> None:
    seed(env, upstream)
    blank_fields(env)
    commits: list[int] = []

    with Session(env.db.core) as session:
        event.listen(session, "after_commit", lambda _s: commits.append(1))
        summary = rebuild_companies(session, env.repo(), at(5), batch_size=2)
        session.rollback()

    assert summary.updated == 5
    assert len(commits) >= 3
    assert all(env.company(num)["domain"] for num in NUMBERS)


def test_rebuild_counts_an_unreadable_payload_and_continues(env: Env, upstream: Upstream) -> None:
    seed(env, upstream)
    blank_fields(env)
    bad = NUMBERS[2]
    with env.db.owner.begin() as conn:
        conn.execute(
            text(
                "UPDATE core.company_source_row SET payload = '{}'::jsonb "
                "WHERE source_ref = :n AND is_current"
            ),
            {"n": bad},
        )

    summary = rebuild(env, batch_size=2)

    assert summary == CompanyRebuildSummary(checked=5, updated=4, invalid=1)
    assert env.company(bad)["name"] == f"Company {bad}"
    assert env.company(bad)["domain"] is None


@pytest.mark.parametrize("broken", [None, "{not json"], ids=["missing", "broken"])
def test_rebuild_without_a_category_list_keeps_stored_sectors(
    env: Env, upstream: Upstream, clone_path: Path, broken: str | None
) -> None:
    seed(env, upstream)
    with env.db.owner.begin() as conn:
        conn.execute(text("UPDATE core.company SET domain = NULL"))
    if broken is None:
        (clone_path / "categories.json").unlink()
    else:
        (clone_path / "categories.json").write_text(broken, encoding="utf-8")

    rebuild(env)

    for num in NUMBERS:
        row = env.company(num)
        assert row["category"] == "Cyber Security"
        assert row["domain"] == f"c{num}.example.com"


def test_rebuild_uses_the_clone_and_never_fetches(
    env: Env, upstream: Upstream, tmp_path: Path, clone_path: Path
) -> None:
    seed(env, upstream)
    blank_fields(env)
    gone = TechmapRepo((tmp_path / "no-such-repository").as_uri(), clone_path)

    assert rebuild(env, gone).updated == 5


def test_rebuild_without_a_clone_is_an_error(env: Env, upstream: Upstream, tmp_path: Path) -> None:
    seed(env, upstream)
    blank_fields(env)
    empty = tmp_path / "never-cloned"

    with pytest.raises(TechmapSyncError):
        rebuild(env, TechmapRepo(upstream.url, empty))

    assert not (empty / "companies").exists()
    assert env.company(NUMBERS[0])["domain"] is None


def test_rebuild_is_refused_while_a_sync_holds_the_lock(env: Env, upstream: Upstream) -> None:
    seed(env, upstream)
    blank_fields(env)
    with env.db.core.connect() as holder:
        holder.execute(text("SELECT pg_advisory_lock(:k)"), {"k": LOCK_ID})
        try:
            with pytest.raises(SyncAlreadyRunning):
                rebuild(env)
        finally:
            holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_ID})

    assert env.company(NUMBERS[0])["domain"] is None
    assert rebuild(env).updated == 5


def test_a_later_sync_still_records_a_real_change(env: Env, upstream: Upstream) -> None:
    seed(env, upstream)
    blank_fields(env)
    rebuild(env)
    changed = NUMBERS[0]
    events_before = len(env.events())
    upstream.put(changed, body(changed, websiteUrl="https://moved.example.org"))
    upstream.commit()

    summary = env.sync(at(6))

    assert summary.changed == 1
    assert [c["field"] for c in env.changes(changed)] == ["domain"]
    assert env.event_keys()[events_before:] == [str(env.company(changed)["id"])]
    assert env.count("core.company_change") == 1


# ---------------------------------------------------------------- command line


def set_cli_env(env: Env, monkeypatch: pytest.MonkeyPatch, upstream: Upstream, clone: Path) -> None:
    url = env.db.core.url.render_as_string(hide_password=False)
    monkeypatch.setenv("RADAR_DB_CORE_URL", url)
    monkeypatch.setenv("RADAR_TECHMAP_URL", upstream.url)
    monkeypatch.setenv("RADAR_TECHMAP_PATH", str(clone))


def test_command_prints_the_three_counts(
    env: Env,
    upstream: Upstream,
    clone_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seed(env, upstream)
    blank_fields(env)
    set_cli_env(env, monkeypatch, upstream, clone_path)

    assert cli.main(["companies", "rebuild"]) == 0

    out = capsys.readouterr().out
    for label, value in (("checked", 5), ("updated", 5), ("invalid", 0)):
        assert re.search(rf"{label}\D{{0,3}}{value}\b", out), out
    assert env.company(NUMBERS[0])["category"] == "Cyber Security"


def test_command_without_a_clone_exits_with_1_and_a_message(
    env: Env,
    upstream: Upstream,
    clone_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seed(env, upstream)
    shutil.rmtree(clone_path, onexc=_force_remove)
    set_cli_env(env, monkeypatch, upstream, clone_path)

    assert cli.main(["companies", "rebuild"]) == 1

    err = capsys.readouterr().err
    assert "clone" in err.lower()
    assert "Traceback" not in err


def _force_remove(function: Any, path: str, _error: BaseException) -> None:
    """Git marks its object files read-only, which Windows refuses to delete."""
    Path(path).chmod(0o700)
    function(path)
