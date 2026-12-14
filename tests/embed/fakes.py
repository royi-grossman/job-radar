"""A deterministic embedder for the tests: words hashed into 384 dimensions, L2-normalised."""

import hashlib
import math
import re
from collections.abc import Sequence
from typing import Literal

from job_radar.embed.api import DIMENSIONS, MODEL_NAME

_WORD = re.compile(r"\w+", re.UNICODE)


def hashed_vector(text: str) -> list[float]:
    vector = [0.0] * DIMENSIONS
    for word in _WORD.findall(text.lower()):
        digest = hashlib.sha256(word.encode("utf-8")).digest()
        vector[int.from_bytes(digest[:4], "big") % DIMENSIONS] += 1.0
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0:
        vector[0] = 1.0
        return vector
    return [v / norm for v in vector]


class HashingEmbedder:
    """Records every call, so tests can see what was embedded and how."""

    def __init__(self, name: str = MODEL_NAME) -> None:
        self.name = name
        self.calls: list[tuple[str, list[str]]] = []

    def embed(
        self, texts: Sequence[str], *, kind: Literal["query", "passage"]
    ) -> list[list[float]]:
        self.calls.append((kind, list(texts)))
        return [hashed_vector(t) for t in texts]

    def texts(self, kind: str) -> list[str]:
        return [t for k, batch in self.calls for t in batch if k == kind]

    def call_count(self, kind: str) -> int:
        return sum(1 for k, _ in self.calls if k == kind)


class FlakyEmbedder(HashingEmbedder):
    """Fails on the n-th passage call (counting from 1)."""

    def __init__(self, fail_on_passage_call: int) -> None:
        super().__init__()
        self.fail_on = fail_on_passage_call

    def embed(
        self, texts: Sequence[str], *, kind: Literal["query", "passage"]
    ) -> list[list[float]]:
        if kind == "passage" and self.call_count("passage") + 1 == self.fail_on:
            raise RuntimeError("the model broke")
        return super().embed(texts, kind=kind)
