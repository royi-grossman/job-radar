from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from job_radar.rawstore.api import LocalRawStore


def _put(store: LocalRawStore, source: str, name: str, day: date) -> str:
    return store.put(source, name, b"{}", datetime(day.year, day.month, day.day, 12, tzinfo=UTC))


def test_purge_before_removes_older_days_and_keeps_newer(tmp_path: Path) -> None:
    store = LocalRawStore(tmp_path)
    old = [
        _put(store, "greenhouse", "a", date(2026, 10, 1)),
        _put(store, "greenhouse", "b", date(2026, 10, 1)),
        _put(store, "lever", "c", date(2026, 11, 14)),
    ]
    kept = [
        _put(store, "greenhouse", "d", date(2026, 11, 15)),
        _put(store, "comeet", "e", date(2026, 12, 1)),
    ]

    assert store.purge_before(date(2026, 11, 15)) == 3

    for key in old:
        assert not (tmp_path / key).exists()
    for key in kept:
        assert store.get(key) == b"{}"
    assert store.purge_before(date(2026, 11, 15)) == 0


def test_purge_before_on_a_store_that_has_nothing(tmp_path: Path) -> None:
    assert LocalRawStore(tmp_path).purge_before(date(2026, 12, 1)) == 0
    assert LocalRawStore(tmp_path / "does-not-exist").purge_before(date(2026, 12, 1)) == 0


def test_purge_before_leaves_folders_that_are_not_days(tmp_path: Path) -> None:
    store = LocalRawStore(tmp_path)
    odd = tmp_path / "raw" / "greenhouse" / "notes"
    odd.mkdir(parents=True)
    (odd / "keep.txt").write_text("x")
    assert store.purge_before(date(2030, 1, 1)) == 0
    assert (odd / "keep.txt").exists()


def test_files_never_land_outside_the_base_directory(tmp_path: Path) -> None:
    store = LocalRawStore(tmp_path / "store")
    (tmp_path / "secret.json.gz").write_bytes(b"outside")
    with pytest.raises(ValueError, match="Invalid"):
        store.get("../secret.json.gz")
    with pytest.raises(ValueError, match="Invalid"):
        store.put("..", "x", b"{}", datetime(2026, 12, 1, tzinfo=UTC))
    assert not (tmp_path / "x.json.gz").exists()


def test_a_symlink_pointing_outside_is_refused(tmp_path: Path) -> None:
    base = tmp_path / "store"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.json.gz").write_bytes(b"outside")
    source_dir = base / "raw" / "greenhouse"
    source_dir.mkdir(parents=True)
    try:
        (source_dir / "2026-12-01").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available here")
    with pytest.raises(ValueError, match="outside"):
        LocalRawStore(base).get("raw/greenhouse/2026-12-01/x.json.gz")


def test_iter_keys_skips_temporary_files(tmp_path: Path) -> None:
    store = LocalRawStore(tmp_path)
    key = _put(store, "greenhouse", "a", date(2026, 12, 1))
    (tmp_path / (key + ".tmp")).write_bytes(b"partial")
    assert list(store.iter_keys("greenhouse", date(2026, 12, 1), date(2026, 12, 1))) == [key]


def test_purge_before_does_not_follow_symlinks(tmp_path: Path) -> None:
    base = tmp_path / "store"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.json.gz").write_bytes(b"outside")
    source_dir = base / "raw" / "greenhouse"
    source_dir.mkdir(parents=True)
    try:
        (source_dir / "2026-10-01").symlink_to(outside, target_is_directory=True)
        real = source_dir / "2026-10-02"
        real.mkdir()
        (real / "link.json.gz").symlink_to(outside / "x.json.gz")
    except OSError:
        pytest.skip("symlinks are not available here")
    assert LocalRawStore(base).purge_before(date(2026, 12, 1)) == 0
    assert (outside / "x.json.gz").read_bytes() == b"outside"
