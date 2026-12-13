"""Cloning, fetching and diffing a local stand-in for the techmap repository."""

from pathlib import Path

import pytest

from job_radar.companies.api import FileChange, RepoSnapshot, TechmapRepo, TechmapSyncError
from tests.companies.acceptance.support import CATEGORY, Upstream, company, number, run_git

A, B, C, D, E = (number(i) for i in (1, 2, 3, 4, 5))


def changes(snapshot: RepoSnapshot) -> set[tuple[FileChange, str]]:
    return set(snapshot.changes)


def seeded(upstream: Upstream) -> str:
    for num in (A, B, C):
        upstream.put(num, company(f"Company {num}", categoryId=CATEGORY["Invented"]))
    return upstream.commit("first")


def test_a_missing_folder_is_cloned_and_every_company_file_is_added(
    upstream: Upstream, clone_path: Path
) -> None:
    head = seeded(upstream)

    snapshot = TechmapRepo(upstream.url, clone_path).sync(None)

    assert snapshot.head == head
    assert snapshot.full is True
    assert changes(snapshot) == {
        (FileChange.ADDED, A),
        (FileChange.ADDED, B),
        (FileChange.ADDED, C),
    }
    assert (clone_path / "companies" / f"{A}.json").is_file()


def test_leading_zeros_of_company_numbers_are_kept(upstream: Upstream, clone_path: Path) -> None:
    upstream.put("000000042", company("Acme"))
    upstream.commit()

    snapshot = TechmapRepo(upstream.url, clone_path).sync(None)

    assert changes(snapshot) == {(FileChange.ADDED, "000000042")}


def test_changes_are_a_single_use_iterator(upstream: Upstream, clone_path: Path) -> None:
    seeded(upstream)

    snapshot = TechmapRepo(upstream.url, clone_path).sync(None)

    assert iter(snapshot.changes) is snapshot.changes
    assert len(list(snapshot.changes)) == 3
    assert list(snapshot.changes) == []


def test_non_json_and_foreign_files_are_ignored_on_a_full_read(
    upstream: Upstream, clone_path: Path
) -> None:
    seeded(upstream)
    upstream.put_raw("companies/notes.txt", b"hello")
    upstream.put_raw("companies/README.md", b"# readme")
    upstream.put_raw("other/000000009.json", b"{}")
    upstream.put_raw("top.json", b"{}")
    upstream.commit("noise")

    snapshot = TechmapRepo(upstream.url, clone_path).sync(None)

    assert {num for _, num in snapshot.changes} == {A, B, C}


def test_nested_folders_inside_companies_are_ignored(upstream: Upstream, clone_path: Path) -> None:
    seeded(upstream)
    upstream.put_raw("companies/sub/000000009.json", b'{"name": "Nested"}')
    upstream.commit("nested")

    snapshot = TechmapRepo(upstream.url, clone_path).sync(None)

    assert {num for _, num in snapshot.changes} == {A, B, C}


def test_only_digit_named_json_files_directly_in_companies_count(
    upstream: Upstream, clone_path: Path
) -> None:
    seeded(upstream)
    upstream.put_raw("companies/index.json", b"{}")
    upstream.put_raw("companies/12ab.json", b"{}")
    upstream.put_raw("companies/000000009.JSON", b"{}")
    upstream.commit("odd names")

    snapshot = TechmapRepo(upstream.url, clone_path).sync(None)

    assert {num for _, num in snapshot.changes} == {A, B, C}


def test_an_existing_folder_without_a_cursor_does_a_full_read_of_the_new_head(
    upstream: Upstream, clone_path: Path
) -> None:
    seeded(upstream)
    TechmapRepo(upstream.url, clone_path).sync(None)
    upstream.put(D, company("Company D"))
    new_head = upstream.commit("more")

    snapshot = TechmapRepo(upstream.url, clone_path).sync(None)

    assert snapshot.head == new_head
    assert snapshot.full is True
    assert changes(snapshot) == {(FileChange.ADDED, num) for num in (A, B, C, D)}


def test_a_cursor_gives_only_the_files_changed_since_then(
    upstream: Upstream, clone_path: Path
) -> None:
    first = seeded(upstream)
    TechmapRepo(upstream.url, clone_path).sync(None)
    upstream.put(D, company("Company D"))  # added
    upstream.put(B, company("Company B", categoryId=CATEGORY["Changed"]))  # modified
    upstream.delete(f"companies/{C}.json")  # deleted
    upstream.put_raw("companies/notes.txt", b"hello")  # not json
    upstream.put_raw("docs/readme.json", b"{}")  # outside companies/
    head = upstream.commit("changes")

    snapshot = TechmapRepo(upstream.url, clone_path).sync(first)

    assert snapshot.head == head
    assert snapshot.full is False
    assert changes(snapshot) == {
        (FileChange.ADDED, D),
        (FileChange.MODIFIED, B),
        (FileChange.DELETED, C),
    }


def test_a_rename_is_one_deletion_and_one_addition(upstream: Upstream, clone_path: Path) -> None:
    body = company("Company A", description="x " * 200, categoryId=CATEGORY["Invented"])
    upstream.put(A, body)
    first = upstream.commit("first")
    TechmapRepo(upstream.url, clone_path).sync(None)
    upstream.rename(A, E)
    upstream.commit("rename")

    snapshot = TechmapRepo(upstream.url, clone_path).sync(first)

    assert changes(snapshot) == {(FileChange.DELETED, A), (FileChange.ADDED, E)}


def test_a_renamed_and_slightly_edited_file_is_still_a_deletion_and_an_addition(
    upstream: Upstream, clone_path: Path
) -> None:
    upstream.put(A, company("Company A", description="x " * 200))
    first = upstream.commit("first")
    TechmapRepo(upstream.url, clone_path).sync(None)
    upstream.rename(A, E)
    upstream.put(E, company("Company A", description="x " * 200, categoryId=CATEGORY["New"]))
    upstream.commit("rename and edit")

    snapshot = TechmapRepo(upstream.url, clone_path).sync(first)

    assert changes(snapshot) == {(FileChange.DELETED, A), (FileChange.ADDED, E)}


def test_changes_over_several_commits_are_one_net_change_per_file(
    upstream: Upstream, clone_path: Path
) -> None:
    first = seeded(upstream)
    TechmapRepo(upstream.url, clone_path).sync(None)
    upstream.put(B, company("Company B", categoryId=CATEGORY["One"]))
    upstream.commit("one")
    upstream.put(B, company("Company B", categoryId=CATEGORY["Two"]))
    upstream.put(D, company("Company D"))
    upstream.commit("two")
    upstream.put(D, company("Company D", categoryId=CATEGORY["Later"]))
    head = upstream.commit("three")

    snapshot = TechmapRepo(upstream.url, clone_path).sync(first)

    assert snapshot.head == head
    assert sorted(snapshot.changes) == sorted([(FileChange.MODIFIED, B), (FileChange.ADDED, D)])


def test_an_unchanged_head_has_no_changes(upstream: Upstream, clone_path: Path) -> None:
    head = seeded(upstream)
    TechmapRepo(upstream.url, clone_path).sync(None)

    snapshot = TechmapRepo(upstream.url, clone_path).sync(head)

    assert snapshot.head == head
    assert snapshot.full is False
    assert list(snapshot.changes) == []


def test_a_commit_that_touches_nothing_in_companies_has_no_changes(
    upstream: Upstream, clone_path: Path
) -> None:
    first = seeded(upstream)
    TechmapRepo(upstream.url, clone_path).sync(None)
    upstream.put_raw("README.md", b"# about")
    head = upstream.commit("readme")

    snapshot = TechmapRepo(upstream.url, clone_path).sync(first)

    assert snapshot.head == head
    assert snapshot.full is False
    assert list(snapshot.changes) == []


def test_a_cursor_older_than_the_shallow_clone_is_followed_by_deepening_the_history(
    upstream: Upstream, clone_path: Path
) -> None:
    first = seeded(upstream)
    upstream.put(B, company("Company B", categoryId=CATEGORY["Changed"]))
    upstream.commit("two")
    upstream.put(D, company("Company D"))
    upstream.commit("three")
    upstream.put(E, company("Company E"))
    head = upstream.commit("four")
    TechmapRepo(upstream.url, clone_path).sync(None)  # shallow clone at ``head``

    snapshot = TechmapRepo(upstream.url, clone_path).sync(first)

    assert snapshot.head == head
    assert snapshot.full is False
    assert changes(snapshot) == {
        (FileChange.MODIFIED, B),
        (FileChange.ADDED, D),
        (FileChange.ADDED, E),
    }


def test_a_cursor_that_does_not_exist_upstream_falls_back_to_a_full_read(
    upstream: Upstream, clone_path: Path
) -> None:
    head = seeded(upstream)
    TechmapRepo(upstream.url, clone_path).sync(None)

    snapshot = TechmapRepo(upstream.url, clone_path).sync(
        "0123456789abcdef0123456789abcdef01234567"
    )

    assert snapshot.head == head
    assert snapshot.full is True
    assert {num for _, num in snapshot.changes} == {A, B, C}


def test_a_rewritten_upstream_history_falls_back_to_a_full_read(
    upstream: Upstream, clone_path: Path
) -> None:
    seeded(upstream)
    upstream.put(D, company("Company D"))
    old_head = upstream.commit("old tip")
    TechmapRepo(upstream.url, clone_path).sync(None)
    # Rewrite: a brand-new root commit replaces the whole history.
    upstream.delete(f"companies/{D}.json")
    upstream.put(E, company("Company E"))
    run_git(upstream.path, "checkout", "-q", "--orphan", "rewritten")
    run_git(upstream.path, "add", "-A")
    run_git(upstream.path, "commit", "-q", "-m", "squashed")
    run_git(upstream.path, "branch", "-q", "-M", "main")
    new_head = upstream.head()
    assert new_head != old_head

    snapshot = TechmapRepo(upstream.url, clone_path).sync(old_head)

    assert snapshot.head == new_head
    assert snapshot.full is True
    assert {num for _, num in snapshot.changes} == {A, B, C, E}


def test_a_repository_that_cannot_be_cloned_raises_a_sync_error(tmp_path: Path) -> None:
    missing = (tmp_path / "nowhere").as_uri()

    with pytest.raises(TechmapSyncError) as error:
        TechmapRepo(missing, tmp_path / "clone").sync(None)

    assert "git" in str(error.value).lower()


def test_a_failed_clone_leaves_no_usable_folder_behind(tmp_path: Path) -> None:
    clone = tmp_path / "clone"
    with pytest.raises(TechmapSyncError):
        TechmapRepo((tmp_path / "nowhere").as_uri(), clone).sync(None)

    assert not (clone / "companies").exists()
