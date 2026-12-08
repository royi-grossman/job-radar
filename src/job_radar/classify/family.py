"""Role family from the posting title."""

from job_radar.classify.matching import TermMatcher, build_matcher
from job_radar.classify.models import Evidence, Field, RoleFamily

# Checked in this order; the first family with a match in the title wins.
_FAMILY_TERMS: tuple[tuple[RoleFamily, tuple[str, ...]], ...] = (
    (
        RoleFamily.FULL_STACK,
        ("full stack", "full-stack", "fullstack", "פול סטאק", "פולסטאק", "פול-סטאק"),
    ),
    (
        RoleFamily.BACKEND,
        (
            "backend",
            "back-end",
            "back end",
            "server side",
            "server-side",
            "בקאנד",
            "בק-אנד",
            "בק אנד",
            "צד שרת",
        ),
    ),
    (
        RoleFamily.FRONTEND,
        (
            "frontend",
            "front-end",
            "front end",
            "UI developer",
            "UI engineer",
            "פרונטאנד",
            "פרונט-אנד",
            "פרונט אנד",
            "פרונט",
        ),
    ),
    (
        RoleFamily.MOBILE,
        ("mobile", "iOS", "Android", "React Native", "Flutter", "מובייל", "אנדרואיד"),
    ),
    (
        RoleFamily.QA,
        (
            "QA",
            "test automation",
            "automation engineer",
            "automation developer",
            "tester",
            "SDET",
            "בודק",
            "בודקת",
            "בדיקות",
            "אוטומציה",
        ),
    ),
    (
        RoleFamily.DEVOPS,
        (
            "devops",
            "SRE",
            "site reliability",
            "platform engineer",
            "infrastructure engineer",
            "cloud engineer",
            "דבאופס",
            "תשתיות",
        ),
    ),
    (
        RoleFamily.ML,
        (
            "machine learning",
            "ML engineer",
            "AI engineer",
            "deep learning",
            "computer vision",
            "NLP",
            "למידת מכונה",
        ),
    ),
    (
        RoleFamily.DATA,
        (
            "data engineer",
            "data scientist",
            "data analyst",
            "BI developer",
            "BI analyst",
            "דאטה",
            "אנליסט",
            "אנליסטית",
        ),
    ),
    (
        RoleFamily.EMBEDDED,
        ("embedded", "firmware", "hardware", "FPGA", "ASIC", "chip", "משובץ", "חומרה", "קושחה"),
    ),
    (
        RoleFamily.SECURITY,
        ("security", "cyber", "AppSec", "penetration", "סייבר", "אבטחת מידע"),
    ),
    (
        RoleFamily.PRODUCT,
        ("product manager", "product owner", "מנהל מוצר", "מנהלת מוצר"),
    ),
    (
        RoleFamily.DESIGN,
        ("designer", "UX", "UI/UX", "מעצב", "מעצבת"),
    ),
    (
        RoleFamily.OTHER,
        (
            "support",
            "helpdesk",
            "sales",
            "marketing",
            "recruiter",
            "HR",
            "account manager",
            "תמיכה",
            "שיווק",
            "מכירות",
            "גיוס",
            "משאבי אנוש",
            "business developer",
            "business development",
            "biz dev",
            "פיתוח עסקי",
            "mechanical engineer",
            "electrical engineer",
            "civil engineer",
            "chemical engineer",
            "process engineer",
            "manufacturing engineer",
            "sales engineer",
            "solutions engineer",
            "מהנדס מכונות",
            "מהנדסת מכונות",
            "מהנדס חשמל",
            "מהנדסת חשמל",
            "מהנדס אזרחי",
            "מהנדסת אזרחית",
            "מהנדס תהליך",
            "מהנדסת תהליך",
        ),
    ),
    (
        RoleFamily.GENERIC,  # algorithm titles are not plain "developer" titles
        ("algorithm developer", "algorithm engineer", "אלגוריתמים"),
    ),
    (
        RoleFamily.SOFTWARE_ENGINEER,
        (
            "software engineer",
            "software developer",
            "developer",
            "programmer",
            "SW engineer",
            "מפתח",
            "מפתחת",
            "מתכנת",
            "מתכנתת",
            "מהנדס תוכנה",
            "מהנדסת תוכנה",
            "מפתח תוכנה",
            "מפתחת תוכנה",
            "software engineering",
            "software development",
            "מפתחי",
            "מפתחים",
            "מתכנתים",
            "מתכנתי",
            "מהנדסי תוכנה",
            "מפתחי תוכנה",
        ),
    ),
    (
        RoleFamily.GENERIC,
        (
            "engineer",
            "R&D engineer",
            "R&D",
            "technical",
            "מהנדס",
            "מהנדסת",
            "פיתוח",
        ),
    ),
)
# "IT" is only a role word in capitals; lowercase "it" is a pronoun.
_IT_TERM = "IT"

_MATCHERS: tuple[tuple[RoleFamily, TermMatcher], ...] = tuple(
    (
        family,
        build_matcher(terms, exact_case=(_IT_TERM,) if family == RoleFamily.OTHER else ()),
    )
    for family, terms in _FAMILY_TERMS
)

_FRONTEND = next(m for f, m in _MATCHERS if f == RoleFamily.FRONTEND)
_BACKEND = next(m for f, m in _MATCHERS if f == RoleFamily.BACKEND)


def _front_and_back(title: str) -> tuple[int, int] | None:
    """A title naming both frontend and backend work is a full stack title."""
    front, back = _FRONTEND.first(title), _BACKEND.first(title)
    if front is None or back is None:
        return None
    return min(front, back)


def find_family(title: str) -> tuple[RoleFamily, Evidence | None]:
    """Family of the (normalised) title, with the matched title span as evidence."""
    for family, matcher in _MATCHERS:
        span = matcher.first(title)
        if family == RoleFamily.FULL_STACK and span is None:
            span = _front_and_back(title)
        if span is not None:
            start, end = span
            return family, Evidence("role_family", Field.TITLE, start, end, title[start:end])
    return RoleFamily.OTHER, None
