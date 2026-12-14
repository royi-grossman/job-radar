"""Fetching the model files: the only code in the project that downloads anything."""

import hashlib
import os
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

__all__ = ["MODEL_FILES", "DownloadError", "ModelFile", "download_model", "http_fetch"]

# A commit of the Hugging Face repository, so the bytes cannot change under the pinned hashes.
_REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
_BASE = f"https://huggingface.co/Xenova/multilingual-e5-small/resolve/{_REVISION}/"
_CHUNK = 1 << 20


class DownloadError(Exception):
    """A model file could not be fetched, or what arrived is not the expected file."""


@dataclass(frozen=True, slots=True)
class ModelFile:
    name: str
    url: str
    size: int
    sha256: str


MODEL_FILES: tuple[ModelFile, ...] = (
    ModelFile(
        "model_int8.onnx",
        _BASE + "onnx/model_int8.onnx",
        118_054_593,
        "4d24e2bc01a447951524466ef533e52944bf48509e6552810bcee1a2711cb02c",
    ),
    ModelFile(
        "tokenizer.json",
        _BASE + "tokenizer.json",
        17_082_730,
        "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    ),
)


def http_fetch(url: str) -> Iterable[bytes]:
    """Stream a URL in chunks. The request carries nothing but the address."""
    if not url.startswith("https://"):
        raise DownloadError("only https downloads are allowed")
    request = urllib.request.Request(url, headers={"User-Agent": "job-radar-model-download"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            while chunk := response.read(_CHUNK):
                yield chunk
    except OSError as exc:
        raise DownloadError(f"download failed ({type(exc).__name__})") from None


def _valid(path: Path, expected: ModelFile) -> bool:
    try:
        if path.stat().st_size != expected.size:
            return False
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while chunk := handle.read(_CHUNK):
                digest.update(chunk)
    except OSError:
        return False
    return digest.hexdigest() == expected.sha256


def _fetch_one(directory: Path, file: ModelFile, fetch: Callable[[str], Iterable[bytes]]) -> None:
    target = directory / file.name
    partial = directory / (file.name + ".part")
    digest = hashlib.sha256()
    size = 0
    try:
        with partial.open("wb") as handle:
            for chunk in fetch(file.url):
                handle.write(chunk)
                digest.update(chunk)
                size += len(chunk)
                if size > file.size:
                    break
        if size != file.size or digest.hexdigest() != file.sha256:
            raise DownloadError(f"{file.name}: size or checksum does not match, file discarded")
        os.replace(partial, target)
    except OSError as exc:
        raise DownloadError(f"{file.name}: cannot write the file ({type(exc).__name__})") from None
    finally:
        partial.unlink(missing_ok=True)


def download_model(
    directory: Path, *, fetch: Callable[[str], Iterable[bytes]] = http_fetch
) -> None:
    """Fetch the model files into ``directory``; files that already match are kept."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DownloadError(f"cannot create the model folder ({type(exc).__name__})") from None
    for file in MODEL_FILES:
        if not _valid(directory / file.name, file):
            _fetch_one(directory, file, fetch)
