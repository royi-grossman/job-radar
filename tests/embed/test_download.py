"""Fetching the model files: pinned sources, size and hash checks, no network."""

import hashlib
from collections.abc import Iterator
from pathlib import Path

import pytest

from job_radar.embed.api import MODEL_FILES, DownloadError, download_model

CHUNK = 1 << 20


def _zeros(size: int) -> Iterator[bytes]:
    left = size
    while left > 0:
        n = min(CHUNK, left)
        left -= n
        yield bytes(n)


def _leftovers(directory: Path) -> list[Path]:
    return list(directory.rglob("*")) if directory.exists() else []


def _files(directory: Path) -> list[Path]:
    return [p for p in _leftovers(directory) if p.is_file()]


def test_the_pinned_files_are_the_two_expected_ones() -> None:
    by_name = {Path(f.name).name: f for f in MODEL_FILES}
    assert set(by_name) == {"model_int8.onnx", "tokenizer.json"}
    assert by_name["model_int8.onnx"].size == 118_054_593
    assert by_name["model_int8.onnx"].sha256 == (
        "4d24e2bc01a447951524466ef533e52944bf48509e6552810bcee1a2711cb02c"
    )
    assert by_name["tokenizer.json"].size == 17_082_730
    assert by_name["tokenizer.json"].sha256 == (
        "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"
    )
    for item in MODEL_FILES:
        assert item.url.startswith("https://huggingface.co/Xenova/multilingual-e5-small/")
        assert "/resolve/main/" not in item.url  # pinned to a revision, not a branch


def test_a_file_of_the_wrong_size_is_rejected_and_leaves_nothing_behind(tmp_path: Path) -> None:
    seen: list[str] = []

    def fetch(url: str) -> Iterator[bytes]:
        seen.append(url)
        yield b"not the model"

    target = tmp_path / "models"
    with pytest.raises(DownloadError):
        download_model(target, fetch=fetch)
    assert seen
    assert seen[0] in {f.url for f in MODEL_FILES}
    assert _files(target) == []


def test_a_file_of_the_right_size_and_the_wrong_hash_is_rejected_and_deleted(
    tmp_path: Path,
) -> None:
    sizes = {f.url: f.size for f in MODEL_FILES}
    assert hashlib.sha256(b"").hexdigest() not in {f.sha256 for f in MODEL_FILES}

    def fetch(url: str) -> Iterator[bytes]:
        return _zeros(sizes[url])

    target = tmp_path / "models"
    with pytest.raises(DownloadError):
        download_model(target, fetch=fetch)
    assert _files(target) == []


def test_an_empty_download_is_rejected(tmp_path: Path) -> None:
    target = tmp_path / "models"
    with pytest.raises(DownloadError):
        download_model(target, fetch=lambda url: iter(()))
    assert _files(target) == []
