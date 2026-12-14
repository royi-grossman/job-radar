"""Checks a model's answer against the posting and turns it into facts."""

import json
import re
from dataclasses import replace
from typing import Any, Final

from job_radar.classify.llm.prompt import PROMPT_VERSION
from job_radar.classify.models import (
    Evidence,
    Facts,
    Field,
    Method,
    NormalisedPosting,
    RoleFamily,
    Seniority,
)
from job_radar.classify.normalise import normalise
from job_radar.classify.years import number_value

__all__ = ["InvalidAnswer", "model_version", "parse_answer"]

MAX_YEARS: Final = 30
_FENCE = re.compile(r"\A\s*```[A-Za-z]*\s*\n?(.*?)\n?\s*```\s*\Z", re.DOTALL)
_TOKEN = re.compile(r"\d+(?:\.\d+)?|[A-Za-z]+|[\u05d0-\u05ea]+")
_HEBREW_PREFIXES: Final = "\u05d4\u05d5\u05dc\u05d1\u05de\u05e9"
# Number words `number_value` does not know: the rest of the English teens and tens, and the
# Hebrew forms for one and two.
_MORE_WORDS: Final = {
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "zero": 0,
    "\u05e9\u05e0\u05d4": 1,
    "\u05d0\u05d7\u05ea": 1,
    "\u05e9\u05e0\u05ea\u05d9\u05d9\u05dd": 2,
    "\u05e9\u05ea\u05d9": 2,
    "\u05e9\u05e0\u05d9": 2,
}
_NO_EXPERIENCE = re.compile(
    r"(?<![A-Za-z])(?:no|without)\s+(?:prior\s+)?experience|\u05dc\u05dc\u05d0\s+\u05e0\u05d9\u05e1\u05d9\u05d5\u05df"
    r"|\u05d0\u05d9\u05df\s+\u05e6\u05d5\u05e8\u05da\s+\u05d1\u05e0\u05d9\u05e1\u05d9\u05d5\u05df",
    re.IGNORECASE,
)
_FACT_KEYS: Final = ("role_family", "seniority", "min_years")
# The fewest letters and digits a quote needs: "QA" names a field and "mid" a level.
_MIN_QUOTE: Final = {"role_family": 2, "seniority": 3, "min_years": 3}
# A number alone may count people or products, so the quote must speak of years or experience.
_ABOUT_YEARS = re.compile(
    r"(?<![A-Za-z])(?:years?|yrs?|experience)(?![A-Za-z])|\u05e9\u05e0\u05d4|\u05e9\u05e0\u05d9\u05dd|\u05e9\u05e0\u05d5\u05ea|\u05e9\u05e0\u05ea\u05d9\u05d9\u05dd|\u05e0\u05d9\u05e1\u05d9\u05d5\u05df",
    re.IGNORECASE,
)


class InvalidAnswer(ValueError):
    """The answer is not usable at all; the posting stays as it was."""


def model_version(model: str) -> str:
    """The version stored with facts a model produced: the model and the prompt."""
    return f"{model}/{PROMPT_VERSION}"


def _load(raw: str) -> dict[str, Any]:
    text = raw.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1).strip()
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise InvalidAnswer("the answer is not JSON") from None
    if not isinstance(data, dict):
        raise InvalidAnswer("the answer is not a JSON object")
    return data


def _enum[E: (RoleFamily, Seniority)](kind: type[E], value: object, name: str) -> E:
    if isinstance(value, str):
        try:
            return kind(value)
        except ValueError:
            pass
    raise InvalidAnswer(f"{name} is not an allowed value")


def _years(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidAnswer("min_years is not a whole number")
    if not 0 <= value <= MAX_YEARS:
        raise InvalidAnswer(f"min_years is outside 0-{MAX_YEARS}")
    return value


def _quotes(data: dict[str, Any]) -> dict[str, str | None]:
    quotes = data.get("quotes")
    if not isinstance(quotes, dict):
        raise InvalidAnswer("quotes is not an object")
    found: dict[str, str | None] = {}
    for key in _FACT_KEYS:
        quote = quotes.get(key)
        if quote is not None and not isinstance(quote, str):
            raise InvalidAnswer(f"the {key} quote is not text")
        found[key] = quote
    return found


def _locate(fact: str, quote: str | None, posting: NormalisedPosting) -> Evidence | None:
    """Evidence for an exact quote of whole words, found in the title or else the body.

    A quote too short to prove anything, or one that starts or ends inside a word, is no evidence.
    """
    quote = normalise(quote).strip() if quote else quote
    if not quote or sum(c.isalnum() for c in quote) < _MIN_QUOTE[fact]:
        return None
    whole = re.compile(rf"(?<!\w){re.escape(quote)}(?!\w)")
    for field, text in ((Field.TITLE, posting.title), (Field.BODY, posting.body_text)):
        found = whole.search(text)
        if found:
            return Evidence(fact, field, found.start(), found.end(), quote)
    return None


def _token_value(token: str) -> int | None:
    value = number_value(token)
    if value is None:
        value = _MORE_WORDS.get(token.lower())
    if value is None and token[:1] in _HEBREW_PREFIXES and len(token) > 2:
        return _token_value(token[1:])
    return value


def _names_number(quote: str, years: int) -> bool:
    """True when the quote speaks of years and holds the number, as digits or as a word."""
    if years == 0 and _NO_EXPERIENCE.search(quote):
        return True
    if not _ABOUT_YEARS.search(quote):
        return False
    return any(_token_value(token) == years for token in _TOKEN.findall(quote))


def _replace_evidence(
    evidence: tuple[Evidence, ...], fact: str, new: Evidence | None
) -> tuple[Evidence, ...]:
    kept = tuple(e for e in evidence if e.fact != fact)
    return kept if new is None else (*kept, new)


def parse_answer(raw: str, posting: NormalisedPosting, rules: Facts, model: str) -> Facts:
    """Facts from the model's answer, each one backed by a quote that is really in the posting.

    The rules' facts stay wherever the model adds nothing checkable. When the result is still
    not decided, the rules' facts come back unchanged with method none and this model's
    version, so that the same model is not asked again. Raises ``InvalidAnswer`` for an answer
    that is not usable at all.
    """
    data = _load(raw)
    given = data.get("role_family")
    family = RoleFamily.UNKNOWN if given is None else _enum(RoleFamily, given, "role_family")
    seniority = _enum(Seniority, data.get("seniority"), "seniority")
    years = _years(data.get("min_years"))
    quotes = _quotes(data)

    result = rules
    family_evidence = _locate("role_family", quotes["role_family"], posting)
    if family != RoleFamily.UNKNOWN and family_evidence is not None:
        result = replace(
            result,
            role_family=family,
            evidence=_replace_evidence(result.evidence, "role_family", family_evidence),
        )
    seniority_evidence = _locate("seniority", quotes["seniority"], posting)
    if seniority != Seniority.UNKNOWN and seniority_evidence is not None:
        result = replace(
            result,
            seniority=seniority,
            evidence=_replace_evidence(result.evidence, "seniority", seniority_evidence),
        )
    years_evidence = _locate("min_years", quotes["min_years"], posting)
    if (
        years is not None
        and years_evidence is not None
        and _names_number(years_evidence.text, years)
    ):
        result = replace(
            result,
            min_years=years,
            evidence=_replace_evidence(result.evidence, "min_years", years_evidence),
        )
    version = model_version(model)
    if not result.decided:
        return replace(rules, method=Method.NONE, version=version)
    return replace(result, method=Method.LLM, version=version)
