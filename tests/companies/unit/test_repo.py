from pathlib import Path

import pytest

from job_radar.companies.models import FileChange, TechmapSyncError
from job_radar.companies.repo import TechmapRepo
from tests.companies.unit.gitrepo import FakeTechmap, git


def changes(snapshot_changes: object) -> list[tuple[FileChange, str]]:
    return sorted(snapshot_changes)  # type: ignore[call-overload, no-any-return]


@pytest.fixture
def upstream(tmp_path: Path) -> FakeTechmap:
    fake = FakeTechmap(tmp_path / "upstream")
    fake.write("000000001")
    fake.write("000000002")
    fake.write_raw("companies/notes.txt", "x")
    fake.write_raw("other/000000009.json", "{}")
    fake.write_raw("companies/sub/000000008.json", "{}")
    fake.write_raw("companies/abc.json", "{}")
    fake.commit("first")
    return fake


def make_repo(upstream: FakeTechmap, tmp_path: Path) -> TechmapRepo:
    return TechmapRepo(upstream.url, tmp_path / "clone")


def test_first_sync_clones_and_lists_every_company_file(
    upstream: FakeTechmap, tmp_path: Path
) -> None:
    repo = make_repo(upstream, tmp_path)
    snapshot = repo.sync(None)
    assert snapshot.full
    assert snapshot.head == git(upstream.path, "rev-parse", "HEAD")
    assert changes(snapshot.changes) == [
        (FileChange.ADDED, "000000001"),
        (FileChange.ADDED, "000000002"),
    ]
    assert b"Company 000000001" in repo.read("000000001")


def test_later_sync_lists_added_modified_deleted_and_renamed_files(
    upstream: FakeTechmap, tmp_path: Path
) -> None:
    repo = make_repo(upstream, tmp_path)
    first = repo.sync(None)
    upstream.write("000000003")
    upstream.write("000000001", size="m")
    upstream.remove("000000002")
    upstream.write("000000004")
    upstream.commit("base for rename")
    middle = repo.sync(first.head)
    upstream.rename("000000004", "000000005")
    upstream.write_raw("companies/more.txt", "y")
    upstream.commit("rename")
    snapshot = repo.sync(middle.head)
    assert not snapshot.full
    assert changes(snapshot.changes) == [
        (FileChange.ADDED, "000000005"),
        (FileChange.DELETED, "000000004"),
    ]
    again = repo.sync(first.head)
    assert changes(again.changes) == [
        (FileChange.ADDED, "000000003"),
        (FileChange.ADDED, "000000005"),
        (FileChange.DELETED, "000000002"),
        (FileChange.MODIFIED, "000000001"),
    ]


def test_unchanged_head_has_no_changes(upstream: FakeTechmap, tmp_path: Path) -> None:
    repo = make_repo(upstream, tmp_path)
    first = repo.sync(None)
    snapshot = repo.sync(first.head)
    assert (snapshot.head, snapshot.full) == (first.head, False)
    assert list(snapshot.changes) == []


def test_existing_clone_without_cursor_is_read_in_full(
    upstream: FakeTechmap, tmp_path: Path
) -> None:
    repo = make_repo(upstream, tmp_path)
    repo.sync(None)
    upstream.write("000000003")
    new_head = upstream.commit("more")
    snapshot = repo.sync(None)
    assert snapshot.full and snapshot.head == new_head
    assert len(changes(snapshot.changes)) == 3


def test_cursor_missing_after_history_rewrite_falls_back_to_full_read(
    upstream: FakeTechmap, tmp_path: Path
) -> None:
    repo = make_repo(upstream, tmp_path)
    first = repo.sync(None)
    git(upstream.path, "commit", "--amend", "--quiet", "-m", "rewritten")
    upstream.write("000000003")
    new_head = upstream.commit("after rewrite")
    snapshot = repo.sync(first.head)
    assert snapshot.full and snapshot.head == new_head
    assert len(changes(snapshot.changes)) == 3


def test_shallow_clone_is_deepened_when_the_cursor_is_older_than_it(
    upstream: FakeTechmap, tmp_path: Path
) -> None:
    first_head = git(upstream.path, "rev-parse", "HEAD")
    for number in ("000000003", "000000004"):
        upstream.write(number)
        upstream.commit(number)
    repo = make_repo(upstream, tmp_path)
    repo.sync(None)  # shallow: only the tip
    snapshot = repo.sync(first_head)
    assert not snapshot.full
    assert changes(snapshot.changes) == [
        (FileChange.ADDED, "000000003"),
        (FileChange.ADDED, "000000004"),
    ]


def test_git_failure_carries_command_and_stderr(tmp_path: Path) -> None:
    repo = TechmapRepo((tmp_path / "missing").as_uri(), tmp_path / "clone")
    with pytest.raises(TechmapSyncError, match="clone") as caught:
        repo.sync(None)
    assert "missing" in str(caught.value)


def test_git_timeout_is_reported(upstream: FakeTechmap, tmp_path: Path) -> None:
    repo = TechmapRepo(upstream.url, tmp_path / "clone", timeout=0.0001)
    with pytest.raises(TechmapSyncError, match="timed out"):
        repo.sync(None)
