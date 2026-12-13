"""The local clone of the techmap repository: clone, fetch and the list of changed files."""

import json
import logging
import os
import re
import shutil
import stat
import subprocess
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

from job_radar.companies.models import FileChange, RepoSnapshot, TechmapSyncError

log = logging.getLogger(__name__)

_COMPANY_FILE = re.compile(r"^companies/(\d+)\.json$")
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "GCM_INTERACTIVE": "never"}
_COMMIT_ID = re.compile(r"^[0-9a-f]{7,40}$")
_STATUS_KINDS = {"A": FileChange.ADDED, "M": FileChange.MODIFIED, "T": FileChange.MODIFIED}
DEFAULT_TIMEOUT_SECONDS = 300.0
DEFAULT_TECHMAP_URL = "https://github.com/mluggy/techmap.git"
DEFAULT_TECHMAP_PATH = "./var/techmap"


def _company_number(path: str) -> str | None:
    """The company number of a ``companies/{number}.json`` path, else None."""
    match = _COMPANY_FILE.match(path)
    return match.group(1) if match else None


def _parse_diff(output: str) -> Iterator[tuple[FileChange, str]]:
    """Changes from ``git diff --name-status -z``; a rename is a delete plus an add."""
    fields = iter(output.split("\0"))
    for status in fields:
        if not status:
            continue
        letter = status[0]
        if letter in "RC":
            old, new = next(fields), next(fields)
            if letter == "R" and (number := _company_number(old)) is not None:
                yield FileChange.DELETED, number
            if (number := _company_number(new)) is not None:
                yield FileChange.ADDED, number
            continue
        number = _company_number(next(fields))
        if number is None:
            continue
        if letter == "D":
            yield FileChange.DELETED, number
        elif letter in _STATUS_KINDS:
            yield _STATUS_KINDS[letter], number


class TechmapRepo:
    """A clone of the techmap repository kept at ``path``."""

    def __init__(self, url: str, path: Path, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self.url = url
        self.path = path
        self.timeout = timeout

    def company_file(self, company_number: str) -> Path:
        return self.path / "companies" / f"{company_number}.json"

    def read(self, company_number: str) -> bytes:
        """The bytes of one company file in the current checkout."""
        return self.company_file(company_number).read_bytes()

    def has_clone(self) -> bool:
        return (self.path / ".git").exists()

    def categories(self) -> Mapping[str, str]:
        """Sector names by category id, from ``categories.json`` in the current checkout.

        A missing or unusable file gives an empty mapping and one warning.
        """
        source = self.path / "categories.json"
        try:
            data = json.loads(source.read_bytes())
        except (OSError, ValueError) as exc:
            log.warning("cannot read %s (%s); sectors are left as they are", source, exc)
            return {}
        if not isinstance(data, dict) or not all(
            isinstance(name, str) and name.strip() for name in data.values()
        ):
            log.warning("%s is not a map of names; sectors are left as they are", source)
            return {}
        return {key: name.strip() for key, name in data.items()}

    def _git(self, *args: str, cwd: Path | None = None, check: bool = True) -> str:
        command = ["git", *args]
        try:
            done = subprocess.run(
                command,
                cwd=cwd,
                env={**os.environ, **_GIT_ENV},
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=self.timeout,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise TechmapSyncError(f"{' '.join(command)}: {exc}") from exc
        if check and done.returncode != 0:
            raise TechmapSyncError(f"{' '.join(command)} failed: {done.stderr.strip()}")
        return done.stdout if done.returncode == 0 else ""

    def _succeeds(self, *args: str) -> bool:
        """Whether a git command exits with 0 (used for yes/no questions)."""
        command = ["git", *args]
        try:
            done = subprocess.run(
                command,
                cwd=self.path,
                env={**os.environ, **_GIT_ENV},
                capture_output=True,
                timeout=self.timeout,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise TechmapSyncError(f"{' '.join(command)}: {exc}") from exc
        return done.returncode == 0

    def _has_commit(self, commit: str) -> bool:
        return self._succeeds("cat-file", "-e", f"{commit}^{{commit}}")

    def _head(self) -> str:
        return self._git("rev-parse", "HEAD", cwd=self.path).strip()

    def _full_read(self) -> Iterator[tuple[FileChange, str]]:
        listing = self._git(
            "ls-tree", "-r", "-z", "--name-only", "HEAD", "--", "companies/", cwd=self.path
        )
        for path in listing.split("\0"):
            if (number := _company_number(path)) is not None:
                yield FileChange.ADDED, number

    def _update_checkout(self, *, shallow: bool) -> None:
        fetch = (
            ["fetch", "--depth", "1", "origin", "HEAD"] if shallow else ["fetch", "origin", "HEAD"]
        )
        self._git(*fetch, cwd=self.path)
        self._git("reset", "--quiet", "--hard", "FETCH_HEAD", cwd=self.path)

    def _usable(self) -> bool:
        """Whether ``path`` holds a clone with a readable head commit."""
        return (self.path / ".git").exists() and self._succeeds("rev-parse", "--verify", "HEAD")

    def _remove_clone(self) -> None:
        def make_writable(func: Callable[[str], object], target: str, _exc: object) -> None:
            os.chmod(target, stat.S_IWRITE)  # read-only git objects on Windows
            func(target)

        shutil.rmtree(self.path, onexc=make_writable)

    def _clone(self) -> None:
        """Clone into ``path``; a failed clone leaves no folder behind."""
        had_content = self.path.is_dir() and any(self.path.iterdir())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._git("clone", "--depth", "1", "--", self.url, str(self.path))
        except TechmapSyncError:
            if self.path.exists() and not had_content:
                self._remove_clone()
            raise

    def sync(self, since_commit: str | None) -> RepoSnapshot:
        """Clone or update the repository; return its head and the files changed since a commit."""
        if since_commit is not None and not _COMMIT_ID.match(since_commit):
            log.warning("techmap cursor %r is not a commit id; reading every file", since_commit)
            since_commit = None
        if (self.path / ".git").exists() and not self._usable():
            log.warning("techmap clone at %s is unusable; cloning again", self.path)
            self._remove_clone()
        if not (self.path / ".git").exists():
            self._clone()
            return RepoSnapshot(self._head(), True, self._full_read())
        if since_commit is None:
            self._update_checkout(shallow=True)
            return RepoSnapshot(self._head(), True, self._full_read())
        self._update_checkout(shallow=False)
        head = self._head()
        if head == since_commit:
            return RepoSnapshot(head, False, iter(()))
        if not self._has_commit(since_commit) and (
            self._git("rev-parse", "--is-shallow-repository", cwd=self.path).strip() == "true"
        ):
            self._git("fetch", "--unshallow", "origin", cwd=self.path)
        if not self._has_commit(since_commit) or not self._succeeds(
            "merge-base", "--is-ancestor", since_commit, head
        ):
            log.warning(
                "techmap cursor %s is not in the repository; reading every file", since_commit
            )
            return RepoSnapshot(head, True, self._full_read())
        diff = self._git(
            "diff",
            "--name-status",
            "-z",
            "-M",
            since_commit,
            head,
            "--",
            "companies/",
            cwd=self.path,
        )
        return RepoSnapshot(head, False, _parse_diff(diff))
