"""``job-radar embed``: store vectors for the CV and for every open posting that changed."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from job_radar.db.api import Posting, PostingEmbedding, ProfileEmbedding
from job_radar.embed.text import content_hash, cv_text, posting_text

__all__ = ["EmbedReport", "Embedder", "run_embed"]


class Embedder(Protocol):
    """Turns text into L2-normalised vectors; applies the model's own input prefixes."""

    name: str

    def embed(
        self, texts: Sequence[str], *, kind: Literal["query", "passage"]
    ) -> list[list[float]]: ...


@dataclass(slots=True, frozen=True)
class EmbedReport:
    cv_embedded: bool
    postings_embedded: int
    postings_skipped: int


def _embed_cv(
    session_factory: sessionmaker[Session], embedder: Embedder, text: str, user_id: int
) -> bool:
    digest = content_hash(text, embedder.name)
    with session_factory.begin() as session:
        stored = session.execute(
            select(ProfileEmbedding.content_hash).where(
                ProfileEmbedding.user_id == user_id, ProfileEmbedding.model == embedder.name
            )
        ).scalar_one_or_none()
        if stored == digest:
            return False
        (vector,) = embedder.embed([text], kind="query")
        stmt = insert(ProfileEmbedding).values(
            user_id=user_id,
            model=embedder.name,
            embedding=vector,
            content_hash=digest,
        )
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=["user_id", "model"],
                set_={
                    "embedding": stmt.excluded.embedding,
                    "content_hash": stmt.excluded.content_hash,
                    "embedded_at": func.now(),
                },
            )
        )
    return True


def _embed_batch(
    session_factory: sessionmaker[Session], embedder: Embedder, after_id: int, batch_size: int
) -> tuple[int, int, int] | None:
    """Embed the next batch of open postings after ``after_id``.

    Returns the last id seen, how many were embedded and how many were up to date; ``None``
    when there are no more postings.
    """
    with session_factory.begin() as session:
        rows = session.execute(
            select(Posting.id, Posting.title, Posting.body_text, PostingEmbedding.content_hash)
            .outerjoin(
                PostingEmbedding,
                (PostingEmbedding.posting_id == Posting.id)
                & (PostingEmbedding.model == embedder.name),
            )
            .where(Posting.closed_at.is_(None), Posting.id > after_id)
            .order_by(Posting.id)
            .limit(batch_size)
        ).all()
        if not rows:
            return None
        todo: list[tuple[int, str, str]] = []
        for posting_id, title, body, stored in rows:
            text = posting_text(title, body)
            digest = content_hash(text, embedder.name)
            if digest != stored:
                todo.append((posting_id, text, digest))
        if todo:
            vectors = embedder.embed([text for _, text, _ in todo], kind="passage")
            stmt = insert(PostingEmbedding).values(
                [
                    {
                        "posting_id": posting_id,
                        "model": embedder.name,
                        "embedding": vector,
                        "content_hash": digest,
                    }
                    for (posting_id, _, digest), vector in zip(todo, vectors, strict=True)
                ]
            )
            session.execute(
                stmt.on_conflict_do_update(
                    index_elements=["posting_id", "model"],
                    set_={
                        "embedding": stmt.excluded.embedding,
                        "content_hash": stmt.excluded.content_hash,
                        "embedded_at": func.now(),
                    },
                )
            )
    return rows[-1][0], len(todo), len(rows) - len(todo)


def run_embed(
    session_factory: sessionmaker[Session],
    embedder: Embedder,
    *,
    cv_path: Path,
    user_id: int = 1,
    batch_size: int = 32,
) -> EmbedReport:
    """Embed the CV and the open postings whose text or model changed; safe to run again.

    A CV problem raises ``CvError`` before anything is written. Each batch is one transaction,
    so an interrupted run keeps what it finished.
    """
    text = cv_text(cv_path)
    cv_embedded = _embed_cv(session_factory, embedder, text, user_id)
    embedded = skipped = 0
    last_id = 0
    while (step := _embed_batch(session_factory, embedder, last_id, batch_size)) is not None:
        last_id, done, unchanged = step
        embedded += done
        skipped += unchanged
    return EmbedReport(cv_embedded, embedded, skipped)
