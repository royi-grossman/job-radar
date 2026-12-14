"""Helpers for the language-model stage tests: invented postings, answers, a fake model."""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.engine import Engine

from job_radar.classify import consumer
from job_radar.classify.api import Facts, NormalisedPosting, PostingForClassify, normalise_posting
from tests.classify.acceptance.consumer_support import (
    add_company,
    add_posting,
    classified_keys,
    discovered,
    facts_row,
    run_handler,
)
from tests.conftest import MigratedDb

MODEL = "test-model-1"
PROMPT_VERSION = "llm-1"
STORED_VERSION = f"{MODEL}/{PROMPT_VERSION}"

Messages = list[dict[str, str]]

SENIOR_TITLE = "Software Engineer"
SENIOR_BODY = (
    "You will own the architecture of the platform and mentor other engineers.\n"
    "We work in small teams."
)
SENIOR_QUOTE = "own the architecture of the platform and mentor other engineers"


def years_body(token: str) -> str:
    return f"Candidates with {token} hands-on practice with queues are preferred."


YEARS_TITLE = "Backend Developer"
HEBREW_TITLE = "מפתח/ת Backend"
HEBREW_BODY = "דרוש/ה מי שבנה שירותים במשך שבע שנים ויוביל את הצוות."


def posting(title: str = SENIOR_TITLE, body: str = SENIOR_BODY) -> NormalisedPosting:
    return normalise_posting(PostingForClassify(title=title, body_text=body))


def answer(
    *,
    role_family: str | None = "software_engineer",
    min_years: Any = None,
    seniority: str = "unknown",
    quotes: Mapping[str, Any] | None = None,
    **extra: Any,
) -> str:
    """A model answer as JSON text; ``quotes`` keys not given are null."""
    given = {"role_family": None, "seniority": None, "min_years": None, **(quotes or {})}
    return json.dumps(
        {
            "role_family": role_family,
            "min_years": min_years,
            "seniority": seniority,
            "quotes": given,
            **extra,
        },
        ensure_ascii=False,
    )


def senior_answer(quote: str = SENIOR_QUOTE) -> str:
    return answer(seniority="senior", quotes={"seniority": quote})


def years_answer(years: int, quote: str, family: str = "backend") -> str:
    return answer(role_family=family, min_years=years, quotes={"min_years": quote})


@dataclass(slots=True)
class FakeModel:
    """A stand-in for the provider: records every call and answers by a rule."""

    reply: Callable[[Messages], str] | str
    calls: list[Messages] = field(default_factory=list)

    def __call__(self, messages: Messages) -> str:
        self.calls.append(messages)
        return self.reply if isinstance(self.reply, str) else self.reply(messages)


def make_undecided(
    db: MigratedDb, title: str = SENIOR_TITLE, body: str = SENIOR_BODY, company_name: str = "Acme"
) -> int:
    """A posting the rules cannot decide, with its stored facts (method none)."""
    company = add_company(db.owner, company_name)
    posting_id = add_posting(db.owner, title, body, company)
    run_handler(db.core, consumer.handle, discovered(posting_id, company))
    assert facts_row(db.core, posting_id)["method"] == "none"
    return posting_id


def reclassify(db: MigratedDb, posting_id: int, event_id: int = 2) -> None:
    """Deliver one more `posting.discovered` event for the posting to the consumer."""
    with db.core.connect() as conn:
        company = conn.execute(
            text("SELECT company_id FROM core.posting WHERE id = :i"), {"i": posting_id}
        ).scalar_one()
    run_handler(db.core, consumer.handle, discovered(posting_id, company, event_id))


def classified_count(engine: Engine) -> int:
    return len(classified_keys(engine))


def row_without_clock(db: MigratedDb, posting_id: int) -> dict[str, Any]:
    row = dict(facts_row(db.core, posting_id))
    row.pop("classified_at", None)
    return row


def chat_response(content: str) -> httpx.Response:
    return httpx.Response(
        200, json={"choices": [{"message": {"role": "assistant", "content": content}}]}
    )


def evidence_is_sound(facts: Facts, p: NormalisedPosting) -> bool:
    """Every evidence text is non-empty and sits at its offsets in the normalised field."""
    for e in facts.evidence:
        source = p.title if e.field.value == "title" else p.body_text
        if not e.text or source[e.start : e.end] != e.text:
            return False
    return True
