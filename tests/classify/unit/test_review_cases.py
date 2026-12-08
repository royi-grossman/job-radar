# ruff: noqa: RUF001  # Hebrew letters are intended here
import pytest

from job_radar.classify.api import (
    Facts,
    PostingForClassify,
    RoleFamily,
    RulesStage,
    Seniority,
    normalise_posting,
)
from job_radar.classify.sections import SectionKind, line_kinds


def facts(title: str, body: str = "") -> Facts:
    return RulesStage().facts(normalise_posting(PostingForClassify(title, body)))


@pytest.mark.parametrize(
    "body",
    [
        "- 2 years of experience\nNice to have:\n- 5 years experience with Kubernetes",
        "- 2 years of experience\nAdvantages\n- 5 years experience with Kubernetes",
        "- 2 years of experience\n\nBonus:\n- 5 years experience with Kubernetes",
        "ניסיון של שנתיים\nיתרון:\n- 5 שנות ניסיון בקוברנטיס",
    ],
)
def test_nice_to_have_sections_are_skipped_for_years(body: str) -> None:
    assert facts("Developer", body).min_years == 2


def test_a_blank_line_or_new_heading_ends_a_nice_to_have_section() -> None:
    assert facts("Dev", "Nice to have:\n- Go\n\n- 4 years of experience").min_years == 4
    assert facts("Dev", "Nice to have:\n- Go\nDuties:\n- 4 years of experience").min_years == 4


def test_requirement_sections_give_experience_context() -> None:
    assert facts("Dev", "What you need:\n- 3-5 years in backend").min_years == 3
    assert facts("Dev", "דרישות התפקיד:\n3+ שנים בפיתוח").min_years == 3
    assert facts("Dev", "Requirements\n- 3+ years in backend").min_years == 3
    assert facts("Dev", "Responsibilities:\n- 3+ years in backend").min_years is None


def test_nice_to_have_sections_hide_entry_wording() -> None:
    body = "Nice to have:\n- a junior position background\nDuties:\n- code"
    assert facts("Developer", body).seniority == Seniority.UNKNOWN


def test_section_kinds_by_line() -> None:
    kinds = [kind for _, _, kind in line_kinds("a\nNice to have:\nb\n\nc\nRequirements\nd")]
    assert kinds == [
        None,
        SectionKind.NICE_TO_HAVE,
        SectionKind.NICE_TO_HAVE,
        None,
        None,
        SectionKind.REQUIREMENTS,
        SectionKind.REQUIREMENTS,
    ]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("10+ years in the market. Experience is welcome", None),
        ("24 months of experience", 2),
        ("6 months of experience", 0),
        ("36 months experience", 3),
        ("Minimum of three (3) years of experience", 3),
        ("five (5) years of experience", 5),
        ("3.5 years of experience", 3),
        ("0.5 years of experience", 0),
        ("2-3.5 years of experience", 2),
    ],
)
def test_number_forms(body: str, expected: int | None) -> None:
    assert facts("Developer", body).min_years == expected


@pytest.mark.parametrize(
    "title",
    [
        "Software Engineering Interns",
        "Graduates Software Engineer",
        "Junior Developers",
        "Students Wanted",
        "משרה לסטודנטים",
        "מפתחי ג'וניורים",
        "ג'וניורים",
        "משרה לבוגרים",
    ],
)
def test_plural_entry_words_in_titles(title: str) -> None:
    assert facts(title).seniority == Seniority.ENTRY


@pytest.mark.parametrize("title", ["מפתחי תוכנה", "Software Engineering Interns", "מתכנתים"])
def test_plural_software_titles(title: str) -> None:
    assert facts(title).role_family == RoleFamily.SOFTWARE_ENGINEER


@pytest.mark.parametrize(
    "body",
    [
        "You will work alongside junior developers",
        "Our junior colleagues need support",
        "junior and senior engineers sit together",
    ],
)
def test_junior_in_body_needs_a_set_phrase(body: str) -> None:
    assert facts("Software Engineer", body).seniority == Seniority.UNKNOWN


@pytest.mark.parametrize(
    "body",
    [
        "This is a junior position",
        "A junior role in our team",
        "Junior-level opening",
        "Suitable for juniors",
        "Juniors are welcome",
        "זו משרת ג'וניור",
        "מתאים לג'וניורים",
        "ג'וניורים מוזמנים",
    ],
)
def test_body_junior_phrases_are_entry(body: str) -> None:
    assert facts("Software Engineer", body).seniority == Seniority.ENTRY
