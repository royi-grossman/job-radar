"""``job-radar classify-llm``: a language model reads the postings the rules left undecided.

Only postings that are not known to be abroad are sent, so a paid model never reads roles the
lists hide by default.

Every posting is its own short transaction, and no model call is made inside one.
"""

import json
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from job_radar.classify.llm.answer import InvalidAnswer, model_version, parse_answer
from job_radar.classify.llm.client import LlmFailed, LlmUnavailable
from job_radar.classify.llm.prompt import build_messages, input_hash
from job_radar.classify.models import Facts, Method, NormalisedPosting, PostingForClassify
from job_radar.classify.normalise import normalise_posting
from job_radar.classify.rules import RulesStage
from job_radar.classify.store import save_facts
from job_radar.db.api import Posting, PostingFacts
from job_radar.events.api import Topic, enqueue

__all__ = ["LlmCounts", "export_prompts", "import_answers", "run_llm"]

log = logging.getLogger("job_radar.classify.llm")

BATCH_SIZE: Final = 200
MAX_CONSECUTIVE_FAILURES: Final = 5
_RULES: Final = RulesStage()
_FACTS: Final = PostingFacts.__table__

Complete = Callable[[list[dict[str, str]]], str]


@dataclass(slots=True)
class LlmCounts:
    """What a run did; ``skipped`` is a posting that no longer needed a model or changed."""

    decided: int = 0
    undecided: int = 0
    rejected: int = 0
    failed: int = 0
    skipped: int = 0


@dataclass(slots=True, frozen=True)
class _Candidate:
    posting_id: int
    posting: NormalisedPosting
    rules: Facts
    messages: list[dict[str, str]]
    digest: str


def _candidate(session: Session, posting_id: int, *, lock: bool = False) -> _Candidate | None:
    """The posting as the model would see it, when it is open and still needs a model.

    That is: open, stored facts with method none, and the rules still cannot decide it.
    With ``lock`` the facts row is held until the transaction ends.
    """
    row = session.execute(
        select(Posting.title, Posting.body_text, Posting.closed_at).where(Posting.id == posting_id)
    ).first()
    if row is None or row.closed_at is not None:
        return None
    query = select(_FACTS.c.method).where(_FACTS.c.posting_id == posting_id)
    method = session.execute(query.with_for_update() if lock else query).scalar_one_or_none()
    if method != Method.NONE.value:
        return None
    normalised = normalise_posting(PostingForClassify(row.title, row.body_text))
    rules = _RULES.facts(normalised)
    if rules.decided:
        return None
    messages = build_messages(normalised)
    return _Candidate(posting_id, normalised, rules, messages, input_hash(messages))


def _ids(engine: Engine, model: str | None, limit: int | None) -> Iterator[int]:
    """Ids of open postings not abroad with facts of method none, without those this model did."""
    last = 0
    produced = 0
    version = None if model is None else model_version(model)
    while limit is None or produced < limit:
        size = BATCH_SIZE if limit is None else min(BATCH_SIZE, limit - produced)
        query = (
            select(Posting.id)
            .join(_FACTS, _FACTS.c.posting_id == Posting.id)
            .where(
                Posting.closed_at.is_(None),
                Posting.in_israel.is_not(False),
                Posting.id > last,
                _FACTS.c.method == Method.NONE.value,
            )
            .order_by(Posting.id)
            .limit(size)
        )
        if version is not None:
            query = query.where(_FACTS.c.rules_version != version)
        with Session(engine) as session:
            ids = list(session.execute(query).scalars())
        if not ids:
            return
        yield from ids
        produced += len(ids)
        last = ids[-1]


def _apply(
    engine: Engine, posting_id: int, digest: str, raw: str, model: str, counts: LlmCounts
) -> None:
    """Check ``raw`` against the posting as it is now and save the facts, in one transaction."""
    with Session(engine) as session, session.begin():
        current = _candidate(session, posting_id, lock=True)
        if current is None or current.digest != digest:
            counts.skipped += 1
            return
        if _already_read_by(session, posting_id, model):
            counts.skipped += 1
            return
        try:
            facts = parse_answer(raw, current.posting, current.rules, model)
        except InvalidAnswer as exc:
            log.warning("posting %s: answer rejected (%s)", posting_id, exc)
            counts.rejected += 1
            return
        changed = save_facts(session, posting_id, facts)
        if facts.method is Method.LLM:
            counts.decided += 1
            if changed:
                company_id = session.execute(
                    select(Posting.company_id).where(Posting.id == posting_id)
                ).scalar_one()
                enqueue(
                    session,
                    Topic.POSTING_CLASSIFIED,
                    str(posting_id),
                    {"posting_id": posting_id, "company_id": company_id},
                )
        else:
            counts.undecided += 1


def _already_read_by(session: Session, posting_id: int, model: str) -> bool:
    version = session.execute(
        select(_FACTS.c.rules_version).where(_FACTS.c.posting_id == posting_id)
    ).scalar_one_or_none()
    return version == model_version(model)


def _read(engine: Engine, posting_id: int) -> _Candidate | None:
    with Session(engine) as session:
        return _candidate(session, posting_id)


def run_llm(
    engine: Engine,
    complete: Complete,
    model: str,
    limit: int | None = None,
    *,
    counts: LlmCounts | None = None,
) -> LlmCounts:
    """Ask the model about up to ``limit`` undecided postings and save what the checks accept.

    ``LlmUnavailable`` from ``complete`` ends the run (what was saved stays); so do repeated
    failures in a row. Pass ``counts`` to keep the numbers when the run ends early.
    """
    counts = LlmCounts() if counts is None else counts
    in_a_row = 0
    for posting_id in _ids(engine, model, limit):
        candidate = _read(engine, posting_id)
        if candidate is None:
            counts.skipped += 1
            continue
        try:
            raw = complete(candidate.messages)  # no transaction is open here
        except LlmFailed as exc:
            log.warning("posting %s: no answer (%s)", posting_id, exc)
            counts.failed += 1
            in_a_row += 1
            if in_a_row >= MAX_CONSECUTIVE_FAILURES:
                raise LlmUnavailable(f"{in_a_row} requests in a row failed; stopping") from None
            continue
        in_a_row = 0
        _apply(engine, posting_id, candidate.digest, raw, model, counts)
    return counts


def export_prompts(engine: Engine, path: Path, limit: int | None = None) -> int:
    """Write one JSON line per undecided posting with the messages the provider would get."""
    written = 0
    with path.open("w", encoding="utf-8", newline="\n") as out:
        for posting_id in _ids(engine, None, limit):
            candidate = _read(engine, posting_id)
            if candidate is None:
                continue
            line = {
                "posting_id": posting_id,
                "input_hash": candidate.digest,
                "messages": candidate.messages,
            }
            out.write(json.dumps(line, ensure_ascii=False) + "\n")
            written += 1
    return written


def _answer_text(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return None


def import_answers(
    engine: Engine, path: Path, model: str, *, counts: LlmCounts | None = None
) -> LlmCounts:
    """Save the answers of a JSON lines file, with the same checks as a live run.

    A line whose hash no longer matches the posting, or whose posting needs no model any
    more, is skipped. A line that cannot be read is counted as rejected.
    """
    counts = LlmCounts() if counts is None else counts
    with path.open(encoding="utf-8") as source:
        for number, line in enumerate(source, start=1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
                posting_id = item["posting_id"]
                digest = item["input_hash"]
                raw = _answer_text(item["answer"])
                if isinstance(posting_id, bool) or not isinstance(posting_id, int):
                    raise TypeError
                if not isinstance(digest, str) or raw is None:
                    raise TypeError
            except (ValueError, KeyError, TypeError):
                log.warning("line %s: not a usable answer line", number)
                counts.rejected += 1
                continue
            _apply(engine, posting_id, digest, raw, model, counts)
    return counts
