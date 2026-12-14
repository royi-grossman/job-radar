"""Checking a model's answer against the posting."""

# ruff: noqa: RUF001

import json

import pytest

from job_radar.classify.api import Field, Method, NormalisedPosting, RoleFamily, Seniority
from job_radar.classify.llm.api import InvalidAnswer, model_version, parse_answer
from job_radar.classify.models import Facts
from tests.classify.unit.llm.support import UNDECIDED_BODY, answer, posting, rules_for

MODEL = "test-model"


def parse(
    raw: str, title: str = "Engineer", body: str | None = None
) -> tuple[NormalisedPosting, Facts]:
    p = posting(
        title,
        body
        if body is not None
        else UNDECIDED_BODY + "\nFour years in the field is what we usually see.",
    )
    return p, parse_answer(raw, p, rules_for(p), MODEL)


def quotes(**overrides: str | None) -> dict[str, str | None]:
    base: dict[str, str | None] = {
        "role_family": "Engineer",
        "seniority": "own services end to end",
        "min_years": "Four years in the field",
    }
    base.update(overrides)
    return base


def test_a_fully_quoted_answer_becomes_llm_facts_with_offsets() -> None:
    p, facts = parse(answer(role_family="devops", quotes=quotes()))
    assert facts.method is Method.LLM
    assert facts.version == f"{MODEL}/llm-1"
    assert (facts.role_family, facts.seniority, facts.min_years) == (
        RoleFamily.DEVOPS,
        Seniority.MID,
        4,
    )
    for item in facts.evidence:
        text = p.title if item.field is Field.TITLE else p.body_text
        assert text[item.start : item.end] == item.text
    assert {e.fact for e in facts.evidence} == {"role_family", "seniority", "min_years"}


def test_the_version_names_the_model_and_the_prompt() -> None:
    assert model_version("claude-haiku-5-5") == "claude-haiku-5-5/llm-1"


def test_an_invented_quote_drops_the_fact() -> None:
    _, facts = parse(answer(role_family="devops", quotes=quotes(seniority="never written")))
    assert facts.seniority is Seniority.UNKNOWN
    assert facts.min_years == 4


def test_a_years_quote_without_its_number_drops_the_years() -> None:
    _, facts = parse(
        answer(role_family="devops", seniority="unknown", quotes=quotes(min_years="in the field"))
    )
    assert facts.min_years is None
    assert facts.method is Method.NONE


def test_the_years_quote_must_hold_the_stated_number() -> None:
    _, facts = parse(
        answer(role_family="devops", seniority="unknown", min_years=7, quotes=quotes())
    )
    assert facts.min_years is None


@pytest.mark.parametrize(
    ("body", "quote", "years"),
    [
        ("We want 5+ years of Python.", "5+ years", 5),
        ("We want three (3) years of Python.", "three (3) years", 3),
        ("Looking for ten years in the field.", "ten years", 10),
        ("דרוש ניסיון של שלוש שנים בפייתון.", "שלוש שנים", 3),
        ("דרוש ניסיון של שנתיים בפייתון.", "שנתיים", 2),
        ("No experience needed.", "No experience", 0),
    ],
)
def test_the_number_may_be_a_digit_or_a_word_in_either_language(
    body: str, quote: str, years: int
) -> None:
    _, facts = parse(
        answer(
            role_family="devops",
            seniority="unknown",
            min_years=years,
            quotes=quotes(seniority=None, min_years=quote),
        ),
        body=body,
    )
    assert facts.min_years == years
    assert facts.method is Method.LLM


def test_a_hebrew_posting_keeps_its_quotes_exact() -> None:
    body = "אנחנו מחפשים מפתחת בקאנד לצוות התשלומים.\nדרושים שלוש שנים של ניסיון."
    p, facts = parse(
        answer(
            role_family="backend",
            seniority="mid",
            min_years=3,
            quotes={
                "role_family": "מפתחת בקאנד",
                "seniority": "מפתחת בקאנד",
                "min_years": "שלוש שנים",
            },
        ),
        title="תפקיד",
        body=body,
    )
    assert facts.method is Method.LLM
    assert facts.min_years == 3
    assert all((p.title + p.body_text).find(e.text) >= 0 for e in facts.evidence)


def test_a_null_or_missing_family_keeps_the_rules_family() -> None:
    p = posting("Backend Developer", UNDECIDED_BODY)
    rules = rules_for(p)
    for family in (None, "missing"):
        data = json.loads(answer(role_family=family, quotes=quotes(role_family=None)))
        if family == "missing":
            del data["role_family"]
        facts = parse_answer(json.dumps(data), p, rules, MODEL)
        assert facts.role_family is RoleFamily.BACKEND
        assert facts.method is Method.LLM


def test_quotes_are_normalised_like_the_posting() -> None:
    body = "We\u2019re hiring \u2014 you own services end to end."
    p, facts = parse(
        answer(
            role_family="devops",
            min_years=None,
            quotes=quotes(seniority="We\u2019re hiring \u2014 you own services", min_years=None),
        ),
        body=body,
    )
    seniority = [e for e in facts.evidence if e.fact == "seniority"]
    assert len(seniority) == 1
    assert p.body_text[seniority[0].start : seniority[0].end] == seniority[0].text


def test_a_valid_family_quote_replaces_the_rules_family() -> None:
    p = posting("Backend Developer", UNDECIDED_BODY + "\nA frontend focused role.")
    facts = parse_answer(
        answer(
            role_family="frontend",
            min_years=None,
            quotes=quotes(role_family="frontend focused", min_years=None),
        ),
        p,
        rules_for(p),
        MODEL,
    )
    assert facts.role_family is RoleFamily.FRONTEND


def test_a_missing_family_quote_keeps_the_rules_family() -> None:
    p = posting("Backend Developer", UNDECIDED_BODY)
    rules = rules_for(p)
    facts = parse_answer(
        answer(
            role_family="frontend", min_years=None, quotes=quotes(role_family=None, min_years=None)
        ),
        p,
        rules,
        MODEL,
    )
    assert facts.role_family is RoleFamily.BACKEND
    assert [e for e in facts.evidence if e.fact == "role_family"] == [
        e for e in rules.evidence if e.fact == "role_family"
    ]
    assert facts.method is Method.LLM


def test_a_still_undecided_result_keeps_the_rules_facts_with_the_model_version() -> None:
    p = posting("Engineer", UNDECIDED_BODY)
    rules = rules_for(p)
    facts = parse_answer(
        answer(
            role_family="unknown",
            seniority="unknown",
            min_years=None,
            quotes={"role_family": None, "seniority": None, "min_years": None},
        ),
        p,
        rules,
        MODEL,
    )
    assert facts.method is Method.NONE
    assert facts.version == f"{MODEL}/llm-1"
    assert (facts.role_family, facts.seniority, facts.min_years, facts.evidence) == (
        rules.role_family,
        rules.seniority,
        rules.min_years,
        rules.evidence,
    )


def test_unknown_keys_are_ignored() -> None:
    raw = json.loads(answer(role_family="devops", quotes=quotes()))
    raw["note"] = "ignore me"
    raw["quotes"]["extra"] = "x"
    _, facts = parse(json.dumps(raw))
    assert facts.method is Method.LLM


def test_a_code_fence_around_the_json_is_accepted() -> None:
    _, facts = parse("```json\n" + answer(role_family="devops", quotes=quotes()) + "\n```")
    assert facts.method is Method.LLM


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not json",
        "[1, 2]",
        '{"role_family": "backend"',
        "Here you go: " + '{"role_family": "backend"}',
    ],
)
def test_malformed_answers_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidAnswer):
        parse(raw)


@pytest.mark.parametrize(
    "overrides",
    [
        {"role_family": "wizard"},
        {"seniority": "principal"},
        {"min_years": 31},
        {"min_years": -1},
        {"min_years": 3.5},
        {"min_years": "3"},
        {"min_years": True},
        {"quotes": "Engineer"},
        {"quotes": {"role_family": 5}},
    ],
)
def test_values_outside_the_allowed_ones_reject_the_answer(overrides: dict[str, object]) -> None:
    with pytest.raises(InvalidAnswer):
        parse(answer(**overrides))


@pytest.mark.parametrize(
    ("title", "body", "values", "quotes", "seniority", "years"),
    [
        (
            "Developer",
            "We lead a team.",
            {"seniority": "senior"},
            {"seniority": "a"},
            "unknown",
            None,
        ),
        (
            "Developer",
            "We lead a team.",
            {"seniority": "senior"},
            {"seniority": "lea"},
            "unknown",
            None,
        ),
        (
            "Developer",
            "A team of 5 developers.",
            {"min_years": 5},
            {"min_years": "5"},
            "unknown",
            None,
        ),
        (
            "Developer",
            "A team of 5 developers.",
            {"min_years": 5},
            {"min_years": "team of 5 developers"},
            "unknown",
            None,
        ),
        (
            "Developer",
            "Needs 5+ years in Go.",
            {"min_years": 5},
            {"min_years": "5+ years"},
            "unknown",
            5,
        ),
        (
            "Developer",
            "נדרשות 5 שנות ניסיון",
            {"min_years": 5},
            {"min_years": "5 שנות ניסיון"},
            "unknown",
            5,
        ),
    ],
)
def test_a_quote_must_be_whole_words_that_speak_of_the_fact(
    title: str,
    body: str,
    values: dict[str, object],
    quotes: dict[str, str],
    seniority: str,
    years: int | None,
) -> None:
    raw = json.dumps(
        {"role_family": None, "min_years": None, "seniority": "unknown", **values, "quotes": quotes}
    )
    p = posting(title, body)
    facts = parse_answer(raw, p, rules_for(p), MODEL)
    assert (facts.seniority.value, facts.min_years) == (seniority, years)


def test_one_letter_does_not_change_the_role_family() -> None:
    p = posting("Developer", "Build things.")
    rules = rules_for(p)
    raw = json.dumps(
        {
            "role_family": "other",
            "min_years": None,
            "seniority": "unknown",
            "quotes": {"role_family": "e"},
        }
    )
    assert parse_answer(raw, p, rules, MODEL).role_family == rules.role_family
