"""RawStore on the local disk (tests, and running without S3)."""

import contextlib
import logging
import os
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path

from job_radar.rawstore.base import (
    KEY_PREFIX,
    check_key,
    compress,
    day_prefix,
    days,
    decompress,
    make_key,
)

SUFFIX = ".json.gz"  # a finished object; temporary files end in .tmp

log = logging.getLogger(__name__)


class LocalRawStore:
    """Same key layout as the S3 store, as files under ``base_dir``."""

    __slots__ = ("_base",)

    def __init__(self, base_dir: Path) -> None:
        self._base = base_dir.resolve()

    def _path(self, key: str) -> Path:
        """The file for ``key``, which must stay inside the base directory."""
        path = (self._base / check_key(key)).resolve()
        if not path.is_relative_to(self._base):
            raise ValueError(f"Key {key!r} points outside the store")
        return path

    def put(self, source_key: str, name: str, body: bytes, fetched_at: datetime) -> str:
        key = make_key(source_key, name, fetched_at)
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temporary name first, so a reader never sees half a file.
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(compress(body))
        os.replace(tmp, path)
        log.debug("stored %s", key)
        return key

    def get(self, key: str) -> bytes:
        return decompress(self._path(key).read_bytes())

    def iter_keys(self, source_key: str, start: date, end: date) -> Iterator[str]:
        day_prefix(source_key, start)  # raises ValueError now, not on the first next()
        return self._iter_keys(source_key, start, end)

    def _iter_keys(self, source_key: str, start: date, end: date) -> Iterator[str]:
        for day in days(start, end):
            prefix = day_prefix(source_key, day)
            folder = self._base / prefix
            if folder.is_dir():
                yield from (
                    f"{prefix}{name}" for name in sorted(os.listdir(folder)) if name.endswith(SUFFIX)
                )

    def purge_before(self, day: date) -> int:
        """Delete the day folders older than ``day``; return how many files were removed.

        This is the local stand-in for the bucket lifecycle rule.
        """
        root = self._base / KEY_PREFIX.rstrip("/")
        if not root.is_dir():
            return 0
        removed = 0
        for source in root.iterdir():
            if source.is_symlink() or not source.is_dir():
                continue
            for folder in source.iterdir():
                if folder.is_symlink() or not folder.is_dir() or not _is_older(folder.name, day):
                    continue
                for file in folder.iterdir():
                    if file.is_symlink() or not file.is_file():
                        continue  # never follow links; the folder then stays
                    file.unlink()
                    removed += 1
                with contextlib.suppress(OSError):  # not empty: something was skipped
                    folder.rmdir()
        log.info("purged %s files older than %s", removed, day)
        return removed


def _is_older(folder_name: str, day: date) -> bool:
    try:
        return date.fromisoformat(folder_name) < day
    except ValueError:
        return False  # not a day folder: leave it alone
