"""Seeding and reading embeddings as the database owner."""

import math
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from job_radar.embed.api import DIMENSIONS, MODEL_NAME

SAMPLE_CV = r"""\documentclass{article}
% private comment about salary
\begin{document}
\begin{center}
{\Huge Dana Example}\\
dana.example@example.test | +972 50-123-4567 | 050-123-4567 \\
\href{https://github.com/dana-example}{github.com/dana-example} \\
www.dana-example.test
\end{center}
\section{Experience}
\textbf{Backend Developer} at Acme Robotics \\
Built Python services with PostgreSQL and Kafka. % hidden note
Saved 30\% of cloud cost and wrote more tests.
Reach me: dana.example@example.test for details
\section{Skills}
Python, SQL, Docker, \emph{FastAPI}
\section{Languages}
English fluent, Hebrew native
\section{Education}
B.Sc. Computer Science
\end{document}
"""


def write_cv(folder: Path, content: str = SAMPLE_CV, name: str = "cv.tex") -> Path:
    path = folder / name
    path.write_text(content, encoding="utf-8")
    return path


def vector_literal(values: list[float]) -> str:
    return "[" + ",".join(repr(float(v)) for v in values) + "]"


def angled(similarity: float) -> list[float]:
    """A unit vector whose cosine with ``axis()`` is ``similarity`` (between -1 and 1)."""
    rest = math.sqrt(max(0.0, 1 - similarity * similarity))
    return [similarity, rest, *([0.0] * (DIMENSIONS - 2))]


def axis() -> list[float]:
    return [1.0, *([0.0] * (DIMENSIONS - 1))]


def put_posting_embedding(
    engine: Engine,
    posting_id: int,
    vector: list[float],
    *,
    model: str = MODEL_NAME,
    content_hash: str = "h",
) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO core.posting_embedding (posting_id, model, embedding, content_hash, "
                "embedded_at) VALUES (:p, :m, CAST(:v AS vector), :h, now())"
            ),
            {"p": posting_id, "m": model, "v": vector_literal(vector), "h": content_hash},
        )


def put_profile_embedding(
    engine: Engine,
    user_id: int,
    vector: list[float],
    *,
    model: str = MODEL_NAME,
    content_hash: str = "h",
) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO core.profile_embedding (user_id, model, embedding, content_hash, "
                "embedded_at) VALUES (:u, :m, CAST(:v AS vector), :h, now())"
            ),
            {"u": user_id, "m": model, "v": vector_literal(vector), "h": content_hash},
        )


def scalar(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar_one()


def count(engine: Engine, table: str, where: str = "true", **params: Any) -> int:
    return int(scalar(engine, f"SELECT count(*) FROM core.{table} WHERE {where}", **params))
