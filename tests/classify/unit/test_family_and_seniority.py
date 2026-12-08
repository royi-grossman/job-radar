import pytest

from job_radar.classify.api import (
    Evidence,
    Field,
    NormalisedPosting,
    PostingForClassify,
    RoleFamily,
    Seniority,
    normalise_posting,
)
from job_radar.classify.family import find_family
from job_radar.classify.rules import RULES_VERSION, RulesStage
from job_radar.classify.seniority import find_seniority


def posting(title: str, body: str = "") -> NormalisedPosting:
    return normalise_posting(PostingForClassify(title, body))


@pytest.mark.parametrize(
    ("title", "family"),
    [
        ("Full Stack Developer", RoleFamily.FULL_STACK),
        ("Fullstack Backend Engineer", RoleFamily.FULL_STACK),
        ("מפתח/ת Full Stack", RoleFamily.FULL_STACK),
        ("מפתח פול סטאק", RoleFamily.FULL_STACK),
        ("Back-end Developer", RoleFamily.BACKEND),
        ("מפתח בקאנד", RoleFamily.BACKEND),
        ("מפתח צד שרת", RoleFamily.BACKEND),
        ("Front End Engineer", RoleFamily.FRONTEND),
        ("מפתח פרונט", RoleFamily.FRONTEND),
        ("מפתחת לפרונט", RoleFamily.FRONTEND),
        ("iOS Developer", RoleFamily.MOBILE),
        ("QA Engineer", RoleFamily.QA),
        ("בודק תוכנה", RoleFamily.QA),
        ("DevOps Engineer", RoleFamily.DEVOPS),
        ("Machine Learning Engineer", RoleFamily.ML),
        ("Junior Data Engineer", RoleFamily.DATA),
        ("אנליסט דאטה", RoleFamily.DATA),
        ("Firmware Developer", RoleFamily.EMBEDDED),
        ("Security Researcher", RoleFamily.SECURITY),
        ("Product Manager", RoleFamily.PRODUCT),
        ("UX Designer", RoleFamily.DESIGN),
        ("Sales Manager", RoleFamily.OTHER),
        ("IT Administrator", RoleFamily.OTHER),
        ("Software Engineer", RoleFamily.SOFTWARE_ENGINEER),
        ("מפתח תוכנה", RoleFamily.SOFTWARE_ENGINEER),
        ("מתכנתת", RoleFamily.SOFTWARE_ENGINEER),
        ("R&D Engineer", RoleFamily.GENERIC),
        ("Algorithm Developer", RoleFamily.GENERIC),
        ("מהנדס", RoleFamily.GENERIC),
        ("Office Coordinator", RoleFamily.OTHER),
        ("", RoleFamily.OTHER),
    ],
)
def test_family_from_title(title: str, family: RoleFamily) -> None:
    assert find_family(posting(title).title)[0] == family


def test_family_ignores_the_body() -> None:
    facts = RulesStage().facts(posting("Office Coordinator", "We use backend and frontend tools"))
    assert facts.role_family == RoleFamily.OTHER


@pytest.mark.parametrize(
    "title",
    ["Follow it up", "Item Writer", "Prefix Gaming", "מפתחיות"],
)
def test_family_does_not_match_inside_longer_words(title: str) -> None:
    assert find_family(posting(title).title)[0] == RoleFamily.OTHER


def test_it_needs_capitals() -> None:
    assert find_family("do it")[0] == RoleFamily.OTHER
    assert find_family("IT Support")[1] == Evidence("role_family", Field.TITLE, 0, 2, "IT")


def test_hebrew_prefix_letters_are_allowed_but_not_other_letters() -> None:
    for prefix in "הולבמש":
        assert find_family(f"{prefix}בקאנד")[0] == RoleFamily.BACKEND
    assert find_family("כבקאנד")[0] == RoleFamily.OTHER
    assert find_family("בקאנדים")[0] == RoleFamily.OTHER


def test_family_evidence_is_the_title_span_without_prefix() -> None:
    title = "Senior ובקאנד Developer"
    family, evidence = find_family(title)
    assert family == RoleFamily.BACKEND
    assert evidence is not None
    assert evidence.text == "בקאנד"
    assert title[evidence.start : evidence.end] == evidence.text


@pytest.mark.parametrize(
    "title",
    ["Senior Engineer", "Sr. Developer", "Tech Lead", "Head of Data", "VP R&D", "מפתח בכיר"],
)
def test_senior_title(title: str) -> None:
    assert find_seniority(posting(title))[0] == Seniority.SENIOR


def test_senior_words_in_body_do_not_count() -> None:
    assert find_seniority(posting("Developer", "Work with senior staff and a lead"))[0] == (
        Seniority.UNKNOWN
    )


@pytest.mark.parametrize(
    ("title", "body"),
    [
        ("Junior Developer", ""),
        ("Developer", "This is a junior position"),
        ("Developer", "Open to new grad applicants"),
        ("Developer", "Entry-level role"),
        ("Intern", ""),
        ("מפתח", "זו משרה לבוגרים"),
        ("בוגר/ת Developer", ""),
        ("Developer", "Recent graduate welcome"),
        ("מפתח ג'וניור", ""),
        ("מפתח", "ללא ניסיון קודם"),
    ],
)
def test_entry_wording(title: str, body: str) -> None:
    assert find_seniority(posting(title, body))[0] == Seniority.ENTRY


def test_senior_title_beats_entry_body() -> None:
    p = posting("Senior Developer", "Junior position")
    seniority, evidence = find_seniority(p)
    assert seniority == Seniority.SENIOR
    assert evidence is not None
    assert evidence.field == Field.TITLE


def test_entry_evidence_prefers_title() -> None:
    _, evidence = find_seniority(posting("Junior Developer", "junior"))
    assert evidence == Evidence("seniority", Field.TITLE, 0, 6, "Junior")


@pytest.mark.parametrize(
    "body",
    [
        "You will mentor junior developers",
        "Mentoring and coaching of junior engineers",
        "Lead, train and guide students",
        "We hire junior and senior engineers",
        "Open to all levels",
        "תנהל ותדריך: הנחיית ג'וניורים בצוות",
        "ניהול סטודנטים",
        "כל הרמות מתאימות",
    ],
)
def test_mentoring_and_all_levels_are_not_entry(body: str) -> None:
    assert find_seniority(posting("Developer", body))[0] == Seniority.UNKNOWN


def test_mentoring_far_from_the_junior_word_still_counts_as_entry() -> None:
    body = "We mentor one two three four five people. Junior role"
    assert find_seniority(posting("Developer", body))[0] == Seniority.ENTRY


def test_entry_wording_does_not_match_inside_longer_words() -> None:
    assert find_seniority(posting("Developer", "international team, internal tools"))[0] == (
        Seniority.UNKNOWN
    )


def test_blanking_keeps_evidence_offsets_in_the_original_text() -> None:
    body = "We mentor junior developers.\nThis is a junior role."
    p = posting("Developer", body)
    _, evidence = find_seniority(p)
    assert evidence is not None
    assert evidence.field == Field.BODY
    assert p.body_text[evidence.start : evidence.end] == evidence.text == "junior role"
    assert evidence.start > body.index("\n")


def test_rules_stage_never_outputs_mid_and_reports_decided_facts() -> None:
    facts = RulesStage().facts(posting("Junior Data Engineer"))
    assert facts.role_family == RoleFamily.DATA
    assert facts.seniority == Seniority.ENTRY
    assert facts.version == RULES_VERSION
    assert {e.fact for e in facts.evidence} == {"role_family", "seniority"}
    assert RulesStage().decide(posting("Backend Developer")) is None
    assert RulesStage().decide(posting("Backend Developer", "junior position")) is not None


@pytest.mark.parametrize(
    "body",
    ["בוגר תואר ראשון במדעי המחשב", "Graduate of a CS program", "A graduate degree is required"],
)
def test_degree_requirements_are_not_entry(body: str) -> None:
    assert find_seniority(posting("Developer", body))[0] == Seniority.UNKNOWN


@pytest.mark.parametrize(
    ("title", "family"),
    [
        ("Frontend/Backend Developer", RoleFamily.FULL_STACK),
        ("מפתח בקאנד ופרונט", RoleFamily.FULL_STACK),
        ("Business Development Representative", RoleFamily.OTHER),
        ("Mechanical Engineer", RoleFamily.OTHER),
        ("מהנדסת חשמל", RoleFamily.OTHER),
        ("Solutions Engineer", RoleFamily.OTHER),
        ("Algorithm Developer", RoleFamily.GENERIC),
        ("מפתח אלגוריתמים", RoleFamily.GENERIC),
    ],
)
def test_family_collisions(title: str, family: RoleFamily) -> None:
    assert find_family(posting(title).title)[0] == family


def test_full_stack_from_both_sides_uses_the_earlier_term_as_evidence() -> None:
    _, evidence = find_family("Backend and Frontend Developer")
    assert evidence is not None
    assert evidence.text == "Backend"


def test_non_technical_titles_are_decided_without_seniority_or_years() -> None:
    facts = RulesStage().decide(posting("Office Coordinator"))
    assert facts is not None
    assert facts.role_family == RoleFamily.OTHER
    assert facts.evidence == ()


def test_seniority_words_also_hit_non_technical_titles() -> None:
    assert find_seniority(posting("Staff Accountant"))[0] == Seniority.SENIOR
