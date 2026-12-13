"""A local git repository that plays the role of the techmap repository."""

import json
import os
import subprocess
from pathlib import Path

CATEGORIES = {"1": "Cyber", "2": "Robotics"}

_ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_TERMINAL_PROMPT": "0",
}


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=cwd, env=_ENV, capture_output=True, text=True, check=True, timeout=60
    )
    return done.stdout.strip()


class FakeTechmap:
    """An upstream repository with ``companies/*.json`` files, changed through commits."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.mkdir(parents=True)
        git(path, "init", "--quiet", "--initial-branch=main")
        (path / "companies").mkdir()
        (path / "categories.json").write_text(json.dumps(CATEGORIES), encoding="utf-8")
        (path / "README.md").write_text("fixture", encoding="utf-8")

    @property
    def url(self) -> str:
        return self.path.as_uri()

    def write(self, number: str, **fields: object) -> None:
        body = {"name": f"Company {number}", **fields}
        (self.path / "companies" / f"{number}.json").write_text(json.dumps(body), encoding="utf-8")

    def write_raw(self, relative: str, text: str) -> None:
        target = self.path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def remove(self, number: str) -> None:
        (self.path / "companies" / f"{number}.json").unlink()

    def rename(self, old: str, new: str) -> None:
        git(self.path, "mv", f"companies/{old}.json", f"companies/{new}.json")

    def commit(self, message: str = "update") -> str:
        git(self.path, "add", "-A")
        git(self.path, "commit", "--quiet", "-m", message)
        return git(self.path, "rev-parse", "HEAD")
