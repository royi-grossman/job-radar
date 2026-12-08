# ruff: noqa: RUF001
"""Minimum years of experience read from title and body."""

import pytest

from job_radar.classify.api import Field

from .support import rules_facts

ENGLISH_WORDS = (
    ("one", 1),
    ("two", 2),
    ("three", 3),
    ("four", 4),
    ("five", 5),
    ("six", 6),
    ("seven", 7),
    ("eight", 8),
    ("nine", 9),
    ("ten", 10),
)

HEBREW_WORDS = (
    ("שלוש", 3),
    ("ארבע", 4),
    ("חמש", 5),
    ("שש", 6),
    ("שבע", 7),
    ("שמונה", 8),
    ("תשע", 9),
    ("עשר", 10),
)


def years(body: str, title: str = "Developer") -> int | None:
    return rules_facts(title, body).min_years


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("0-2 years of experience", 0),
        ("1-3 years of experience", 1),
        ("3-5 years of experience", 3),
        ("3–5 years of experience", 3),
        ("3 to 5 years of experience", 3),
        ("3+ years of experience", 3),
        ("5 or more years of experience", 5),
        ("at least 4 years of experience", 4),
        ("minimum 2 years experience", 2),
        ("minimum of 3 years of experience", 3),
        ("7 years of experience", 7),
        ("3 plus years of experience", 3),
        ("1 year of experience", 1),
        ("2 yrs experience", 2),
        ("2 yr experience", 2),
        ("6 months of experience", 0),
        ("3+ years of Python experience", 3),
        ("3-5 years of Python experience", 3),
        ("3+ years exp", 3),
        ("up to 2 years of experience", 0),
        ("No experience needed", 0),
    ],
)
def test_english_patterns(body: str, expected: int) -> None:
    assert years(body) == expected


@pytest.mark.parametrize(("word", "value"), ENGLISH_WORDS)
def test_english_number_words(word: str, value: int) -> None:
    assert years(f"at least {word} years of experience") == value


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("3-5 שנות ניסיון", 3),
        ("3-5 שנים ניסיון", 3),
        ("3+ שנות ניסיון", 3),
        ("לפחות 4 שנים ניסיון", 4),
        ("לפחות 4 שנות ניסיון", 4),
        ("5 שנות ניסיון", 5),
        ("3 שנות נסיון", 3),
        ("ניסיון של 3 שנים", 3),
        ("מעל 3 שנים ניסיון", 3),
        ("עד 2 שנים ניסיון", 0),
        ("עד 2 שנות ניסיון", 0),
        ("עד שנתיים ניסיון", 0),
        ("שנת ניסיון", 1),
        ("ניסיון של שנה", 1),
        ("שנתיים ניסיון", 2),
        ("ללא ניסיון", 0),
        ("חצי שנה ניסיון", 0),
        ("אין צורך בניסיון", 0),
    ],
)
def test_hebrew_patterns(body: str, expected: int) -> None:
    assert years(body) == expected


@pytest.mark.parametrize(("word", "value"), HEBREW_WORDS)
def test_hebrew_number_words(word: str, value: int) -> None:
    assert years(f"{word} שנות ניסיון") == value


def test_requirement_after_a_heading_line_is_found() -> None:
    assert years("Requirements:\n3+ years of Python") == 3


def test_only_the_comma_clause_with_the_marker_is_skipped() -> None:
    assert years("5 years of experience in Python, Go is an advantage") == 5
    assert years("Go is an advantage, 4 years of experience in Python") == 4


def test_ties_resolve_to_the_earliest_match() -> None:
    facts = rules_facts("Developer", "3 years of experience in Go. 3 years of experience in Rust")
    evidence = [e for e in facts.evidence if e.fact == "min_years"]
    assert len(evidence) == 1
    assert evidence[0].start < 5
    title_first = rules_facts("Developer 3+ years experience", "3 years of experience")
    title_evidence = [e for e in title_first.evidence if e.fact == "min_years"]
    assert title_evidence[0].field is Field.TITLE


def test_no_match_gives_none() -> None:
    assert years("We build things and offer free lunch.") is None
    assert years("") is None


def test_sentence_without_experience_word_is_ignored() -> None:
    assert years("3 years in the industry") is None
    assert years("Requires 3 years of Python") is None
    assert years("We have been around for 4 years") is None


@pytest.mark.parametrize(("value", "expected"), [(15, 15), (16, None), (20, None), (45, None)])
def test_numbers_above_fifteen_are_ignored(value: int, expected: int | None) -> None:
    assert years(f"{value} years of experience") == expected


def test_large_company_numbers_do_not_hide_real_requirement() -> None:
    body = "We have 30 years of experience in the market.\n2 years of experience required."
    assert years(body) == 2


def test_largest_number_wins_across_sentences_and_lines() -> None:
    assert years("3 years of experience in Python. 5 years of experience in Go.") == 5
    assert years("5 years of experience\n3 years of experience") == 5
    assert years("2 years of experience; 4 years of experience") == 4
    assert years("שנתיים ניסיון בפייתון\n4 שנות ניסיון בגו") == 4


def test_title_and_body_are_both_read() -> None:
    assert years("3 years of experience", title="Developer, 5+ years experience") == 5
    assert years("", title="Developer, 4+ years experience") == 4


@pytest.mark.parametrize(
    "body",
    [
        "5 years of experience with Go is a plus",
        "5 years of experience with Go is an advantage",
        "5 years of experience would be an advantage",
        "7 years of experience preferred",
        "nice to have: 6 years of experience",
        "Bonus: 5 years experience",
        "5 שנות ניסיון - יתרון",
        "רצוי 5 שנות ניסיון",
    ],
)
def test_nice_to_have_sentences_are_skipped(body: str) -> None:
    assert years(body) is None


@pytest.mark.parametrize(
    "body",
    [
        "2 years of experience. 8 years of experience is a plus",
        "2 years of experience\n8 years of experience is a plus",
        "2 years of experience; 8 years of experience preferred",
        "• 2 years of experience • 8 years of experience is an advantage",
        "2 years of experience · 8 years of experience is a plus",
        "2 שנות ניסיון\n8 שנות ניסיון - יתרון",
    ],
)
def test_nice_to_have_in_another_sentence_does_not_hide_the_requirement(body: str) -> None:
    assert years(body) == 2


def test_acceptance_example_requirement_beats_advantage_sentence() -> None:
    body = "3+ years of experience in Python. Experience with Go - an advantage"
    assert years(body, title="Backend Developer") == 3


def test_years_evidence_is_the_matched_span() -> None:
    facts = rules_facts(
        "Developer", "Intro text.\n3 years of experience in Go. 5+ years of experience"
    )
    evidence = [e for e in facts.evidence if e.fact == "min_years"]
    assert len(evidence) == 1
    assert evidence[0].field is Field.BODY
    assert "5" in evidence[0].text


def test_years_evidence_in_title() -> None:
    facts = rules_facts("Developer - 4+ years experience")
    evidence = [e for e in facts.evidence if e.fact == "min_years"]
    assert len(evidence) == 1
    assert evidence[0].field is Field.TITLE
    assert "4" in evidence[0].text


def test_no_years_evidence_when_none() -> None:
    assert [e for e in rules_facts("Developer", "text").evidence if e.fact == "min_years"] == []
