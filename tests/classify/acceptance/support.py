# ruff: noqa: RUF001
"""Shared helpers for the classifier acceptance tests."""

from job_radar.classify.api import (
    Facts,
    NormalisedPosting,
    PostingForClassify,
    RulesStage,
    normalise_posting,
)


def normalised(title: str, body: str = "") -> NormalisedPosting:
    return normalise_posting(PostingForClassify(title=title, body_text=body))


def rules_facts(title: str, body: str = "") -> Facts:
    return RulesStage().facts(normalised(title, body))


# Invented postings covering English and Hebrew, used by the invariant tests.
EXAMPLE_POSTINGS: tuple[tuple[str, str], ...] = (
    (
        "Senior Backend Engineer",
        "You will mentor junior developers.\n5+ years of experience in Python.",
    ),
    ("Software Engineer", "0-2 years of experience"),
    ("R&D Engineer", ""),
    ("Junior Data Engineer", "Entry level welcome.\nExperience with SQL is an advantage."),
    ("מפתח/ת Full Stack", "עד שנתיים ניסיון"),
    (
        "Backend Developer",
        "3+ years of experience in Python. Experience with Go - an advantage",
    ),
    ("QA Engineer", "junior position"),
    ("Sales Manager", ""),
    ("Backend Developer", "We build things."),
    ("בוגר/ת מדעי המחשב - מפתחים/ות", "ללא ניסיון\nמשרת סטודנט"),
    ("מפתחת פרונט", "ניסיון של שנה\nלפחות 3 שנים ניסיון ב-React - יתרון"),
    ("Receptionist", "Greet visitors  \t and answer\x00 calls."),
    ("Staff Engineer", "at least four years of experience; mentor interns • all levels"),
    ("מהנדס/ת תשתיות", "חמש שנות ניסיון\u200f ‘צוות’ ״מצוין״"),
    ("Software Developer", "ﬁnd bugs; 2–4 years experience; Ｐｙｔｈｏｎ"),
)
