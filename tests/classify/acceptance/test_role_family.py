"""Role family is read from the title only, in a fixed priority order."""

import pytest

from job_radar.classify.api import Field, RoleFamily

from .support import rules_facts

F = RoleFamily

FAMILY_TITLES: tuple[tuple[str, RoleFamily], ...] = (
    ("Full Stack Developer", F.FULL_STACK),
    ("Fullstack Engineer", F.FULL_STACK),
    ("Full-Stack Developer", F.FULL_STACK),
    ("מפתח פול סטאק", F.FULL_STACK),
    ("מפתח פולסטאק", F.FULL_STACK),
    ("מפתחת פול-סטאק", F.FULL_STACK),
    ("Backend Developer", F.BACKEND),
    ("Back-end Engineer", F.BACKEND),
    ("Back End Developer", F.BACKEND),
    ("Server Side Developer", F.BACKEND),
    ("Server-side Developer", F.BACKEND),
    ("מפתח בקאנד", F.BACKEND),
    ("מפתח בק-אנד", F.BACKEND),
    ("מפתח בק אנד", F.BACKEND),
    ("מפתח צד שרת", F.BACKEND),
    ("Frontend Developer", F.FRONTEND),
    ("Front-end Developer", F.FRONTEND),
    ("Front End Engineer", F.FRONTEND),
    ("UI Developer", F.FRONTEND),
    ("UI Engineer", F.FRONTEND),
    ("מפתח פרונטאנד", F.FRONTEND),
    ("מפתח פרונט-אנד", F.FRONTEND),
    ("מפתח פרונט אנד", F.FRONTEND),
    ("מפתח פרונט", F.FRONTEND),
    ("Mobile Developer", F.MOBILE),
    ("iOS Developer", F.MOBILE),
    ("Android Developer", F.MOBILE),
    ("React Native Developer", F.MOBILE),
    ("Flutter Developer", F.MOBILE),
    ("מפתח מובייל", F.MOBILE),
    ("מפתח אנדרואיד", F.MOBILE),
    ("QA Engineer", F.QA),
    ("Test Automation Engineer", F.QA),
    ("Automation Engineer", F.QA),
    ("Automation Developer", F.QA),
    ("Software Tester", F.QA),
    ("SDET", F.QA),
    ("בודק תוכנה", F.QA),
    ("בודקת תוכנה", F.QA),
    ("מהנדס בדיקות", F.QA),
    ("מפתח אוטומציה", F.QA),
    ("DevOps Engineer", F.DEVOPS),
    ("SRE", F.DEVOPS),
    ("Site Reliability Engineer", F.DEVOPS),
    ("Platform Engineer", F.DEVOPS),
    ("Infrastructure Engineer", F.DEVOPS),
    ("Cloud Engineer", F.DEVOPS),
    ("מהנדס דבאופס", F.DEVOPS),
    ("מהנדס תשתיות", F.DEVOPS),
    ("Machine Learning Engineer", F.ML),
    ("ML Engineer", F.ML),
    ("AI Engineer", F.ML),
    ("Deep Learning Researcher", F.ML),
    ("Computer Vision Engineer", F.ML),
    ("NLP Engineer", F.ML),
    ("מהנדס למידת מכונה", F.ML),
    ("Data Engineer", F.DATA),
    ("Data Scientist", F.DATA),
    ("Data Analyst", F.DATA),
    ("BI Developer", F.DATA),
    ("BI Analyst", F.DATA),
    ("מהנדס דאטה", F.DATA),
    ("אנליסט", F.DATA),
    ("אנליסטית", F.DATA),
    ("Embedded Developer", F.EMBEDDED),
    ("Firmware Engineer", F.EMBEDDED),
    ("Hardware Engineer", F.EMBEDDED),
    ("FPGA Engineer", F.EMBEDDED),
    ("ASIC Engineer", F.EMBEDDED),
    ("Chip Engineer", F.EMBEDDED),
    ("מפתח משובץ", F.EMBEDDED),
    ("מהנדס חומרה", F.EMBEDDED),
    ("מפתח קושחה", F.EMBEDDED),
    ("Security Engineer", F.SECURITY),
    ("Cyber Engineer", F.SECURITY),
    ("AppSec Engineer", F.SECURITY),
    ("Penetration Specialist", F.SECURITY),
    ("מומחה סייבר", F.SECURITY),
    ("מהנדס אבטחת מידע", F.SECURITY),
    ("Product Manager", F.PRODUCT),
    ("Product Owner", F.PRODUCT),
    ("מנהל מוצר", F.PRODUCT),
    ("מנהלת מוצר", F.PRODUCT),
    ("Graphic Designer", F.DESIGN),
    ("UX Researcher", F.DESIGN),
    ("UI/UX Designer", F.DESIGN),
    ("מעצב גרפי", F.DESIGN),
    ("מעצבת מוצר", F.DESIGN),
    ("IT Technician", F.OTHER),
    ("Support Specialist", F.OTHER),
    ("Helpdesk Agent", F.OTHER),
    ("Sales Representative", F.OTHER),
    ("Marketing Specialist", F.OTHER),
    ("Recruiter", F.OTHER),
    ("HR Business Partner", F.OTHER),
    ("Account Manager", F.OTHER),
    ("תמיכה טכנית", F.OTHER),
    ("מומחה שיווק", F.OTHER),
    ("נציג מכירות", F.OTHER),
    ("גיוס", F.OTHER),
    ("משאבי אנוש", F.OTHER),
    ("Software Engineer", F.SOFTWARE_ENGINEER),
    ("Software Developer", F.SOFTWARE_ENGINEER),
    ("Developer", F.SOFTWARE_ENGINEER),
    ("Programmer", F.SOFTWARE_ENGINEER),
    ("SW Engineer", F.SOFTWARE_ENGINEER),
    ("מפתח", F.SOFTWARE_ENGINEER),
    ("מפתחת", F.SOFTWARE_ENGINEER),
    ("מתכנת", F.SOFTWARE_ENGINEER),
    ("מתכנתת", F.SOFTWARE_ENGINEER),
    ("מהנדס תוכנה", F.SOFTWARE_ENGINEER),
    ("מהנדסת תוכנה", F.SOFTWARE_ENGINEER),
    ("מפתח תוכנה", F.SOFTWARE_ENGINEER),
    ("מפתחת תוכנה", F.SOFTWARE_ENGINEER),
    ("Engineer", F.GENERIC),
    ("R&D Engineer", F.GENERIC),
    ("R&D", F.GENERIC),
    ("Algorithm Engineer", F.GENERIC),
    ("Technical Specialist", F.GENERIC),
    ("מהנדס", F.GENERIC),
    ("מהנדסת", F.GENERIC),
    ("מהנדס אלגוריתמים", F.GENERIC),
    ("Receptionist", F.OTHER),
    ("Warehouse Operator", F.OTHER),
    ("", F.OTHER),
)


@pytest.mark.parametrize(("title", "expected"), FAMILY_TITLES)
def test_title_maps_to_family(title: str, expected: RoleFamily) -> None:
    assert rules_facts(title).role_family is expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Full Stack Backend Developer", F.FULL_STACK),
        ("Frontend Backend Developer", F.FULL_STACK),
        ("Frontend/Backend Developer", F.FULL_STACK),
        ("מפתח פרונט ובקאנד", F.FULL_STACK),
        ("Business Developer", F.OTHER),
        ("Business Development Manager", F.OTHER),
        ("Biz Dev", F.OTHER),
        ("פיתוח עסקי", F.OTHER),
        ("Mechanical Engineer", F.OTHER),
        ("Electrical Engineer", F.OTHER),
        ("Civil Engineer", F.OTHER),
        ("Chemical Engineer", F.OTHER),
        ("Process Engineer", F.OTHER),
        ("Manufacturing Engineer", F.OTHER),
        ("Solutions Engineer", F.OTHER),
        ("מהנדס מכונות", F.OTHER),
        ("מהנדסת חשמל", F.OTHER),
        ("מהנדס אזרחי", F.OTHER),
        ("מהנדס תהליך", F.OTHER),
        ("Algorithm Developer", F.GENERIC),
        ("Algorithm Engineer", F.GENERIC),
        ("מפתח אלגוריתמים", F.GENERIC),
        ("Android Frontend Developer", F.FRONTEND),
        ("Android QA Engineer", F.MOBILE),
        ("Backend Test Automation Engineer", F.BACKEND),
        ("Sales Engineer", F.OTHER),
        ("Support Engineer", F.OTHER),
        ("Security Software Engineer", F.SECURITY),
        ("Data Engineer (Python)", F.DATA),
        ("Platform Engineer, Kubernetes", F.DEVOPS),
        ("מפתח/ת Full Stack", F.FULL_STACK),
        ("מפתח/ת בקאנד", F.BACKEND),
    ],
)
def test_first_family_in_priority_order_wins(title: str, expected: RoleFamily) -> None:
    assert rules_facts(title).role_family is expected


def test_body_never_decides_the_family() -> None:
    facts = rules_facts("Developer", "Our stack: backend, frontend, Android, DevOps, QA, data")
    assert facts.role_family is RoleFamily.SOFTWARE_ENGINEER
    assert rules_facts("Receptionist", "Python backend developer wanted").role_family is F.OTHER


def test_family_matching_is_case_insensitive() -> None:
    assert rules_facts("BACKEND DEVELOPER").role_family is F.BACKEND
    assert rules_facts("full STACK developer").role_family is F.FULL_STACK


def test_it_matches_only_as_uppercase_standalone_token() -> None:
    assert rules_facts("IT Developer").role_family is F.OTHER
    assert rules_facts("Developer, IT").role_family is F.OTHER
    assert rules_facts("It Developer").role_family is F.SOFTWARE_ENGINEER
    assert rules_facts("Digital Developer").role_family is F.SOFTWARE_ENGINEER


def test_latin_terms_match_whole_words_only() -> None:
    assert rules_facts("Immobile Developer").role_family is F.SOFTWARE_ENGINEER
    assert rules_facts("Insecurity Developer").role_family is F.SOFTWARE_ENGINEER


def test_hebrew_terms_match_whole_tokens_with_optional_prefix() -> None:
    assert rules_facts("מפתח בבקאנד").role_family is F.BACKEND
    assert rules_facts("מפתח ובקאנד").role_family is F.BACKEND
    assert rules_facts("מפתח פרונטלי").role_family is F.SOFTWARE_ENGINEER


def test_family_evidence_is_the_matched_title_span() -> None:
    facts = rules_facts("Senior Backend Developer")
    evidence = [e for e in facts.evidence if e.fact == "role_family"]
    assert len(evidence) == 1
    assert evidence[0].field is Field.TITLE
    assert evidence[0].text.casefold().replace("-", "") == "backend"


def test_title_without_technical_word_is_other_with_no_family_evidence() -> None:
    facts = rules_facts("Receptionist")
    assert facts.role_family is RoleFamily.OTHER
    assert [e for e in facts.evidence if e.fact == "role_family"] == []
