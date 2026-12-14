"""The logo index can be read ahead on a background thread without ever failing startup."""

import logging
from collections.abc import Mapping
from pathlib import Path

import pytest

from job_radar.companies.api import LogoIndex


def _write_logo(root: Path, number: str) -> None:
    (root / "logos").mkdir()
    (root / "companies").mkdir()
    (root / "logos" / "a.png").write_bytes(b"x")
    (root / "companies" / f"{number}.json").write_text('{"logoFile": "logos/a.png"}')


def test_warming_in_the_background_reads_the_index(tmp_path: Path) -> None:
    _write_logo(tmp_path, "7")
    index = LogoIndex(tmp_path)
    index.warm_in_background().join(timeout=5)
    # The files are gone, so only a warmed index still knows the logo.
    (tmp_path / "companies" / "7.json").unlink()
    assert index.has("7")


def test_a_failing_warm_up_is_logged_and_not_raised(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken(LogoIndex):
        __slots__ = ()

        def _names(self) -> Mapping[str, str]:
            raise RuntimeError("disk gone")

    with caplog.at_level(logging.ERROR):
        Broken(tmp_path).warm_in_background().join(timeout=5)
    assert "logo index" in caplog.text
