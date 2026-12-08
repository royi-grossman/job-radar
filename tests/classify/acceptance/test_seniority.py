# ruff: noqa: RUF001
"""Seniority: senior markers in the title, entry markers in title or body."""

import pytest

from job_radar.classify.api import Field, Seniority

from .support import rules_facts

SENIOR_TITLES = (
    "Senior Developer",
    "Sr Developer",
    "Sr. Developer",
    "Lead Developer",
    "Team Lead Developer",
    "Tech Lead",
    "Principal Engineer",
    "Staff Engineer",
    "Software Architect",
    "Head of Engineering",
    "Engineering Manager",
    "Director of Engineering",
    "VP R&D",
    "Chief Architect",
    "Expert Developer",
    "מפתח בכיר",
    "מפתחת בכירה",
    "ראש צוות פיתוח",
    "מפתח מוביל",
    "מפתחת מובילה",
    "ארכיטקט תוכנה",
    "ארכיטקטית תוכנה",
    "מנהל פיתוח",
    "מנהלת פיתוח",
    "ראש תחום פיתוח",
    "מפתח/ת בכיר/ה",
)

ENTRY_TITLES = (
    "Junior Developer",
    "Jr Developer",
    "Jr. Developer",
    "Graduate Developer",
    "Grad Developer",
    "New Grad Software Engineer",
    "Entry Level Developer",
    "Entry-Level Developer",
    "Software Intern",
    "Software Engineering Internship",
    "Student Developer",
    "מפתח ג'וניור",
    "מפתחת ג'וניורית",
    "מפתח ג׳וניור",
    "מפתח בוגר",
    "מפתחת בוגרת",
    "משרת סטודנט",
    "מפתח סטודנט",
    "מפתחת סטודנטית",
    "מתמחה בפיתוח",
    "מפתח/ת ג'וניור/ית",
)

ENTRY_BODIES = (
    "This is a junior position.",
    "Jr. role",
    "Great for a recent graduate.",
    "Fresh graduate welcome.",
    "Graduate program.",
    "New grad welcome.",
    "Entry level candidates are welcome.",
    "Entry-level role.",
    "Internship available.",
    "Intern wanted.",
    "We hire a student part time.",
    "No experience required.",
    "ללא ניסיון קודם",
    "אין צורך בניסיון",
    "בוגר טרי",
    "משרה לבוגרים",
    "משרת בוגר",
    "משרת סטודנט",
    "מתאים לג'וניור",
)


@pytest.mark.parametrize("title", SENIOR_TITLES)
def test_senior_title(title: str) -> None:
    assert rules_facts(title).seniority is Seniority.SENIOR


@pytest.mark.parametrize("title", ENTRY_TITLES)
def test_entry_title(title: str) -> None:
    assert rules_facts(title).seniority is Seniority.ENTRY


@pytest.mark.parametrize("body", ENTRY_BODIES)
def test_entry_body(body: str) -> None:
    assert rules_facts("Developer", body).seniority is Seniority.ENTRY


@pytest.mark.parametrize(
    "body",
    [
        "בוגר תואר ראשון במדעי המחשב",
        "Graduate of a CS program.",
        "Degree: graduate in computer science.",
    ],
)
def test_degree_requirement_is_not_entry(body: str) -> None:
    assert rules_facts("Developer", body).seniority is Seniority.UNKNOWN


def test_senior_words_also_hit_non_technical_titles() -> None:
    assert rules_facts("Staff Accountant").seniority is Seniority.SENIOR


def test_senior_beats_entry_across_title_and_body() -> None:
    assert rules_facts("Senior Developer", "junior friendly team").seniority is Seniority.SENIOR
    assert rules_facts("Senior Junior Developer").seniority is Seniority.SENIOR
    assert rules_facts("מפתח בכיר", "מתאים גם לג'וניור").seniority is Seniority.SENIOR


def test_senior_words_in_the_body_do_not_make_a_posting_senior() -> None:
    facts = rules_facts("Developer", "You will work with senior engineers and a team lead.")
    assert facts.seniority is Seniority.UNKNOWN


def test_unknown_when_nothing_matches_and_mid_is_never_produced() -> None:
    assert rules_facts("Developer", "Build services.").seniority is Seniority.UNKNOWN
    for title, body in (("Developer", "3-5 years of experience"), ("Software Engineer", "")):
        assert rules_facts(title, body).seniority is not Seniority.MID


@pytest.mark.parametrize(
    "body",
    [
        "You will mentor junior developers.",
        "You will mentor a junior developer.",
        "Mentoring junior engineers is part of the job.",
        "coach interns",
        "guide students",
        "lead junior developers",
        "manage graduates",
        "train junior engineers",
        "supervise interns",
        "mentor and train our junior developers",
        "Mentor Junior Developers",
        "הנחיית ג'וניור בצוות",
        "חניכת ג'וניור",
        "להנחות ג'וניור",
        "לחנוך ג'וניור",
        "ניהול ג'וניור",
        "הובלת ג'וניור",
    ],
)
def test_mentoring_juniors_is_not_entry_evidence(body: str) -> None:
    assert rules_facts("Developer", body).seniority is Seniority.UNKNOWN


@pytest.mark.parametrize(
    "body",
    [
        "Open to junior and senior candidates.",
        "All levels are welcome.",
        "כל הרמות מוזמנות",
    ],
)
def test_all_levels_phrases_are_not_entry_evidence(body: str) -> None:
    assert rules_facts("Developer", body).seniority is Seniority.UNKNOWN


def test_negative_pattern_does_not_hide_other_entry_words() -> None:
    body = "You will mentor junior developers.\nEntry level candidates are welcome."
    assert rules_facts("Developer", body).seniority is Seniority.ENTRY


def test_senior_title_with_mentoring_body_is_senior() -> None:
    facts = rules_facts("Senior Backend Engineer", "You will mentor junior developers.")
    assert facts.seniority is Seniority.SENIOR


def test_senior_evidence_comes_from_the_title() -> None:
    facts = rules_facts("Senior Backend Engineer", "mentor juniors")
    evidence = [e for e in facts.evidence if e.fact == "seniority"]
    assert len(evidence) == 1
    assert evidence[0].field is Field.TITLE
    assert evidence[0].text.casefold() == "senior"


def test_entry_evidence_prefers_the_title() -> None:
    facts = rules_facts("Junior Developer", "A student position.")
    evidence = [e for e in facts.evidence if e.fact == "seniority"]
    assert len(evidence) == 1
    assert evidence[0].field is Field.TITLE
    assert evidence[0].text.casefold() == "junior"


def test_entry_evidence_in_the_body() -> None:
    facts = rules_facts("Developer", "This is a junior position.")
    evidence = [e for e in facts.evidence if e.fact == "seniority"]
    assert len(evidence) == 1
    assert evidence[0].field is Field.BODY
    assert evidence[0].text.casefold() == "junior"


def test_no_seniority_evidence_when_unknown() -> None:
    facts = rules_facts("Developer", "Build services.")
    assert [e for e in facts.evidence if e.fact == "seniority"] == []
