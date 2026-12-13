"""Failure handling: foreign boards, unreadable files, broken clones, interrupts, locking."""

import logging
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from job_radar.companies.api import SyncAlreadyRunning, TechmapRepo, TechmapSyncError
from job_radar.companies.store import store_companies
from job_radar.companies.sync import LOCK_ID, sync_techmap
from job_radar.db.api import AtsBoard, BoardStatus, RunStatus, SourceCursor, SourceRun
from tests.companies.unit.gitrepo import FakeTechmap

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
T1 = T0 + timedelta(days=1)


def test_boards_found_by_other_means_are_not_revived_or_updated(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001", comeetId="acme/1.1")
    upstream.commit()
    sync_techmap(session, repo, T0)
    board = session.scalars(select(AtsBoard)).one()
    board.found_by = "manual"
    board.status = BoardStatus.OFF.value
    board.extra = {"note": "mine"}
    session.commit()
    upstream.write("000000001", comeetId="acme/1.1", size="m")
    upstream.commit()
    sync_techmap(session, repo, T1)
    session.expire_all()
    board = session.scalars(select(AtsBoard)).one()
    assert (board.status, board.extra) == (BoardStatus.OFF.value, {"note": "mine"})


def test_unreadable_file_fails_the_batch_and_keeps_the_cursor(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    upstream.write("000000001")
    upstream.commit()

    def broken(self: TechmapRepo, number: str) -> bytes:
        raise PermissionError(number)

    monkeypatch.setattr(TechmapRepo, "read", broken)
    with pytest.raises(PermissionError):
        sync_techmap(session, repo, T0)
    assert session.get(SourceCursor, "techmap") is None
    assert session.scalars(select(SourceRun)).one().status == RunStatus.FAILED.value


def test_interrupt_marks_the_run_failed_with_counts_so_far(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in ("000000001", "000000002", "000000003"):
        upstream.write(number)
    upstream.commit()
    real = store_companies
    calls: list[int] = []

    def interrupted(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return real(*args, **kwargs)

    monkeypatch.setattr("job_radar.companies.sync.store_companies", interrupted)
    with pytest.raises(KeyboardInterrupt):
        sync_techmap(session, repo, T0, batch_size=2)
    run = session.scalars(select(SourceRun)).one()
    assert (run.status, run.items_new) == (RunStatus.FAILED.value, 2)
    assert session.get(SourceCursor, "techmap") is None


def test_second_sync_is_refused_while_the_lock_is_held(
    session: Session, upstream: FakeTechmap, repo: TechmapRepo
) -> None:
    upstream.write("000000001")
    upstream.commit()
    with session.get_bind().engine.connect() as holder:
        holder.execute(text("SELECT pg_advisory_lock(:k)"), {"k": LOCK_ID})
        try:
            with pytest.raises(SyncAlreadyRunning):
                sync_techmap(session, repo, T0)
            assert session.scalars(select(SourceRun)).all() == []
        finally:
            holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_ID})
    assert sync_techmap(session, repo, T0).created == 1
    assert sync_techmap(session, repo, T1).created == 0  # the lock was released


def test_failed_clone_leaves_no_folder(tmp_path: Path) -> None:
    target = tmp_path / "clone"
    repo = TechmapRepo((tmp_path / "missing").as_uri(), target)
    with pytest.raises(TechmapSyncError):
        repo.sync(None)
    assert not target.exists()


def test_url_is_never_read_as_an_option(tmp_path: Path) -> None:
    target = tmp_path / "clone"
    with pytest.raises(TechmapSyncError):
        TechmapRepo("--upload-pack=touch evil", target).sync(None)
    assert not target.exists()
    assert not (tmp_path / "evil").exists()


def test_broken_clone_is_replaced_by_a_fresh_one(upstream: FakeTechmap, repo: TechmapRepo) -> None:
    upstream.write("000000001")
    head = upstream.commit()
    repo.sync(None)
    (repo.path / ".git" / "HEAD").write_text("garbage", encoding="utf-8")
    snapshot = repo.sync(head)
    assert snapshot.full and snapshot.head == head
    assert sorted(snapshot.changes) == [("added", "000000001")]


@pytest.mark.parametrize("cursor", ["main", "ABCDEF1", "abc", "x" * 40, "", "a" * 41])
def test_malformed_cursor_means_full_read(
    upstream: FakeTechmap, repo: TechmapRepo, cursor: str, caplog: pytest.LogCaptureFixture
) -> None:
    upstream.write("000000001")
    upstream.commit()
    repo.sync(None)
    with caplog.at_level(logging.WARNING):
        snapshot = repo.sync(cursor)
    assert snapshot.full
    assert "not a commit id" in caplog.text


def test_git_never_prompts_and_os_errors_become_sync_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict[str, str]] = []

    def fake_run(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["env"])
        raise OSError("git not found")

    monkeypatch.setattr(subprocess, "run", fake_run)
    repo = TechmapRepo("file:///x", tmp_path / "clone")
    with pytest.raises(TechmapSyncError, match="git not found"):
        repo.sync(None)
    assert seen[0]["GIT_TERMINAL_PROMPT"] == "0"
    assert seen[0]["GIT_ASKPASS"] == ""
    assert seen[0]["GCM_INTERACTIVE"] == "never"
    (tmp_path / "clone" / ".git").mkdir(parents=True)
    with pytest.raises(TechmapSyncError):
        repo._succeeds("rev-parse")
