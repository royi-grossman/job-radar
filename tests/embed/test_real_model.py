"""The real model, when its files are installed (skipped otherwise)."""

import math
from pathlib import Path

import pytest

from job_radar.embed.api import DIMENSIONS, MODEL_FILES, load_embedder
from tests.conftest import ROOT

MODELS = ROOT / "var" / "models"

pytestmark = pytest.mark.skipif(
    not all((MODELS / f.name).is_file() for f in MODEL_FILES),
    reason="model files are not installed in var/models",
)


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_a_backend_cv_is_closer_to_a_backend_posting_than_to_a_nurse_posting(
    tmp_path: Path,
) -> None:
    embedder = load_embedder(MODELS)
    (cv,) = embedder.embed(
        ["Backend developer: Python, FastAPI, PostgreSQL, Docker, Kafka, REST APIs."],
        kind="query",
    )
    backend, nurse = embedder.embed(
        [
            "Backend Engineer. Requirements: Python, SQL, REST services, Docker.",
            "Registered Nurse. Requirements: nursing licence, patient care, night shifts.",
        ],
        kind="passage",
    )
    assert len(cv) == DIMENSIONS
    assert _dot(cv, backend) > _dot(cv, nurse)


def test_hebrew_text_embeds_to_unit_vectors() -> None:
    embedder = load_embedder(MODELS)
    vectors = embedder.embed(["מפתח/ת Backend. דרישות: ניסיון בפייתון ובפוסטגרס."], kind="passage")
    assert len(vectors) == 1
    assert len(vectors[0]) == DIMENSIONS
    assert math.sqrt(_dot(vectors[0], vectors[0])) == pytest.approx(1.0, abs=1e-3)
