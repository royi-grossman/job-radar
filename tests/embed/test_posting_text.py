# ruff: noqa: RUF001
"""The text embedded for a posting: title plus requirement sentences, else the start of the body."""

from job_radar.embed.api import content_hash, posting_text

BODY = (
    "About us: we sell widgets and love ping pong tables.\n"
    "Requirements:\n"
    "- 2 years of Python experience\n"
    "- Knowledge of PostgreSQL\n"
    "Benefits:\n"
    "- Free lunch and a gym\n"
)


def test_title_and_requirements_are_kept_and_the_rest_is_left_out() -> None:
    text = posting_text("Backend Engineer", BODY)
    assert "Backend Engineer" in text
    assert "2 years of Python experience" in text
    assert "Knowledge of PostgreSQL" in text
    assert "ping pong" not in text
    assert "Free lunch" not in text


def test_hebrew_requirements_are_found() -> None:
    body = "עלינו: חברה נהדרת\nדרישות:\n- ניסיון בפייתון\n- היכרות עם פוסטגרס\nיתרונות:\n- קפה\n"
    text = posting_text("מפתח/ת Backend", body)
    assert "מפתח/ת Backend" in text
    assert "ניסיון בפייתון" in text
    assert "קפה" not in text


def test_without_a_requirement_section_it_is_the_title_and_the_start_of_the_body() -> None:
    body = "We build robots that fold laundry. " + ("filler words " * 5000) + "THE-VERY-END"
    text = posting_text("Robotics Developer", body)
    assert text.startswith("Robotics Developer")
    assert "We build robots that fold laundry" in text
    assert "THE-VERY-END" not in text
    assert len(text) < len(body)


def test_an_empty_body_gives_the_title() -> None:
    assert posting_text("Data Engineer", "").strip() == "Data Engineer"


def test_the_same_input_gives_the_same_text() -> None:
    assert posting_text("T", BODY) == posting_text("T", BODY)


def test_content_hash_depends_on_text_and_model_and_is_stable() -> None:
    first = content_hash("some text", "model-a")
    assert first == content_hash("some text", "model-a")
    assert first != content_hash("some other text", "model-a")
    assert first != content_hash("some text", "model-b")
    assert isinstance(first, str)
    assert first
