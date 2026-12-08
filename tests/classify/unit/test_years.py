import pytest

from job_radar.classify.api import Field, PostingForClassify, Seniority, normalise_posting
from job_radar.classify.rules import RulesStage
from job_radar.classify.years import find_min_years, number_value


def years(body: str, title: str = "Developer") -> int | None:
    return find_min_years(normalise_posting(PostingForClassify(title, body)))[0]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("3+ years of experience in Python", 3),
        ("At least 4 years of experience", 4),
        ("Minimum of 5 years experience", 5),
        ("2 or more years of experience", 2),
        ("1 year of experience", 1),
        ("2 yrs exp", 2),
        ("one year of experience", 1),
        ("three years of experience", 3),
        ("0-2 years of experience", 0),
        ("1 to 3 years of experience", 1),
        ("2\u20134 years of experience", 2),
        ("5+ years of experience", 5),
        ("Up to 2 years of experience", 0),
        ("No experience required", 0),
        ("6 months of experience", 0),
        ("שנתיים ניסיון", 2),
        ("עד שנתיים ניסיון", 0),
        ("עד 3 שנות ניסיון", 0),
        ("לפחות 3 שנים ניסיון", 3),
        ("ניסיון של 4 שנים", 4),
        ("מעל 2 שנים של ניסיון", 2),
        ("3+ שנות ניסיון", 3),
        ("ניסיון 1-2 שנים", 1),
        ("שלוש שנות ניסיון", 3),
        ("שנת ניסיון", 1),
        ("ניסיון של שנה", 1),
        ("ללא ניסיון", 0),
        ("אין צורך בניסיון", 0),
        ("חצי שנה ניסיון", 0),
    ],
)
def test_year_forms(body: str, expected: int) -> None:
    assert years(body) == expected


@pytest.mark.parametrize(
    "body",
    [
        "Founded 25 years ago",
        "The company has 20+ years of experience",
        "Great team",
        "Experienced engineers wanted",
        "5 years in business",
        "We expect results",
    ],
)
def test_no_years(body: str) -> None:
    assert years(body) is None


def test_range_and_plus_forms_need_experience_context() -> None:
    assert years("10+ years in the market. Experience is welcome") is None
    assert years("2-4 years in a similar role") is None
    assert years("Requirements:\n3+ years in backend work") == 3
    assert years("דרישות:\n2-4 שנים בפיתוח") == 2


def test_largest_number_wins_across_sentences() -> None:
    assert years("2 years of experience in Go.\nExperience: 4 years of Python") == 4


def test_ties_take_the_earliest_match() -> None:
    p = normalise_posting(PostingForClassify("Dev", "3 years of experience. Also 3+ years"))
    value, evidence = find_min_years(p)
    assert value == 3
    assert evidence is not None
    assert evidence.text == "3 years"


def test_nice_to_have_sentences_and_clauses_are_skipped() -> None:
    assert years("5 years of experience in Python, Go is an advantage") == 5
    assert years("Experience: 5 years of Python, 3 years of Go is a plus") == 5
    assert years("Experience with Go: 4 years - an advantage") is None
    assert years("יתרון: 3 שנות ניסיון בגו") is None


def test_plus_alone_is_not_a_marker() -> None:
    assert years("3 years of experience plus a degree") == 3


def test_sentences_split_on_periods_semicolons_and_lines() -> None:
    assert years("5 years of sales. Experience in QA") is None
    assert years("Experience;\n3 years of cooking") is None
    assert years("Use Node.js with 2 years of experience") == 2


def test_title_counts_and_evidence_points_into_the_field() -> None:
    p = normalise_posting(PostingForClassify("Developer, 4+ years of experience", "text"))
    value, evidence = find_min_years(p)
    assert value == 4
    assert evidence is not None
    assert evidence.field == Field.TITLE
    assert p.title[evidence.start : evidence.end] == evidence.text == "4+ years"


def test_body_evidence_offsets_follow_blanked_clauses() -> None:
    body = "Go is a plus, nice\n5 years of experience in Python, Rust is an advantage"
    p = normalise_posting(PostingForClassify("Dev", body))
    value, evidence = find_min_years(p)
    assert value == 5
    assert evidence is not None
    assert p.body_text[evidence.start : evidence.end] == evidence.text == "5 years"


def test_number_value() -> None:
    assert number_value("12") == 12
    assert number_value("Three") == 3
    assert number_value("שמונה") == 8
    assert number_value("eleven") is None


def test_rules_stage_reads_years_and_decides_on_them() -> None:
    p = normalise_posting(PostingForClassify("Backend Developer", "3+ years of experience"))
    facts = RulesStage().decide(p)
    assert facts is not None
    assert facts.min_years == 3
    assert facts.seniority == Seniority.UNKNOWN
    assert [e.fact for e in facts.evidence] == ["role_family", "min_years"]
