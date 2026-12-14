# ruff: noqa: RUF001
"""What of a CV reaches the model: visible text only, never contact details or the name header."""

from pathlib import Path

import pytest

from job_radar.embed.api import CvError, cv_text
from tests.embed.support import write_cv


@pytest.fixture
def stripped(tmp_path: Path) -> str:
    return cv_text(write_cv(tmp_path))


def test_the_body_text_is_kept(stripped: str) -> None:
    for kept in (
        "Backend Developer",
        "Acme Robotics",
        "Built Python services with PostgreSQL and Kafka",
        "Python, SQL, Docker",
        "FastAPI",
        "Computer Science",
        "more tests",
    ):
        assert kept in stripped


def test_the_header_block_and_contact_details_are_gone(stripped: str) -> None:
    for gone in ("Dana", "Example", "example.test", "972", "123-4567", "github", "dana-example"):
        assert gone not in stripped


def test_a_line_with_an_email_is_dropped_whole(stripped: str) -> None:
    assert "Reach me" not in stripped


def test_the_languages_section_is_gone_but_the_next_section_stays(stripped: str) -> None:
    assert "Languages" not in stripped
    assert "fluent" not in stripped
    assert "native" not in stripped
    assert "Education" in stripped


def test_comments_and_commands_are_dropped_and_escaped_percent_is_not_a_comment(
    stripped: str,
) -> None:
    for gone in ("private comment", "salary", "hidden note", "\\", "textbf", "documentclass"):
        assert gone not in stripped
    assert "begin" not in stripped
    assert "30" in stripped
    assert "wrote more tests" in stripped


def test_plain_text_and_markdown_drop_contact_lines_and_the_languages_section(
    tmp_path: Path,
) -> None:
    content = (
        "# Experience\n"
        "Backend Developer building Python services\n"
        "Phone: +972 (50) 123 4567\n"
        "Portfolio: https://dana-example.test/portfolio\n"
        "Profile www.dana-example.test/me\n"
        "Mail dana.example@example.test\n"
        "## Languages\n"
        "English fluent\n"
        "## Education\n"
        "B.Sc. Computer Science\n"
    )
    for name in ("cv.md", "cv.txt"):
        text = cv_text(write_cv(tmp_path, content, name))
        assert "Python services" in text
        assert "Computer Science" in text
        for gone in ("972", "portfolio", "dana-example", "example.test", "Languages", "fluent"):
            assert gone not in text, (name, gone)


def test_hebrew_text_is_kept(tmp_path: Path) -> None:
    content = "# ניסיון\nפיתחתי שירותי צד שרת בפייתון ובפוסטגרס\nמפתח Backend\n"
    text = cv_text(write_cv(tmp_path, content, "cv.txt"))
    assert "פיתחתי שירותי צד שרת בפייתון" in text
    assert "Backend" in text


def test_a_missing_file_is_a_cv_error(tmp_path: Path) -> None:
    with pytest.raises(CvError):
        cv_text(tmp_path / "nope.tex")


def test_an_unreadable_path_is_a_cv_error(tmp_path: Path) -> None:
    with pytest.raises(CvError):
        cv_text(tmp_path)  # a folder


def test_an_unsupported_extension_is_a_cv_error(tmp_path: Path) -> None:
    path = tmp_path / "cv.pdf"
    path.write_bytes(b"%PDF-1.4 not a real file")
    with pytest.raises(CvError):
        cv_text(path)


def test_a_cv_with_nothing_left_after_stripping_is_a_cv_error(tmp_path: Path) -> None:
    only_header = (
        "\\begin{document}\n\\begin{center}\nDana Example\ndana@example.test\n"
        "\\end{center}\n\\end{document}\n"
    )
    with pytest.raises(CvError):
        cv_text(write_cv(tmp_path, only_header))


def test_plain_text_header_and_languages_with_blank_line_are_dropped(tmp_path: Path) -> None:
    cv = tmp_path / "cv.md"
    cv.write_text(
        "Dana Example\nTel Aviv\n\n## Experience\nBuilt Python services.\n\n"
        "## Languages\n\nHebrew - native\nEnglish - fluent\n\n## Skills\nPostgres\n",
        encoding="utf-8",
    )
    text = cv_text(cv)
    assert "Dana" not in text
    assert "Hebrew" not in text
    assert "English" not in text
    assert "Python services" in text
    assert "Postgres" in text
