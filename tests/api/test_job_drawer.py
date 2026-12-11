"""The drawer: original text, evidence offsets mapped to it, score breakdown, flags."""

import logging
import math
from datetime import UTC, datetime
from typing import Any

import pytest

from job_radar.classify.api import PostingForClassify, RulesStage, normalise, run_chain
from tests.api.support import Api
from tests.classify.acceptance.support import EXAMPLE_POSTINGS

pytestmark = pytest.mark.integration


def _seed_classified(api: Api, title: str, body: str) -> tuple[int, list[dict[str, Any]]]:
    company = api.seed.company()
    board = api.seed.board(company)
    posting = api.seed.posting(company, board_id=board, title=title, body=body)
    facts = run_chain(PostingForClassify(title, body), [RulesStage()])
    evidence = [
        {"fact": e.fact, "field": e.field.value, "start": e.start, "end": e.end, "text": e.text}
        for e in facts.evidence
    ]
    api.seed.facts(
        posting,
        facts.role_family.value,
        facts.seniority.value,
        facts.min_years,
        facts.method.value,
        evidence,
    )
    return posting, evidence


def test_drawer_has_the_documented_fields(api: Api) -> None:
    company = api.seed.company("Acme")
    board = api.seed.board(company)
    posting = api.seed.posting(
        company, board_id=board, title="Backend Developer", body="Join us.", department="R&D"
    )
    api.seed.facts(posting, "backend", "entry", 1)
    drawer = api.get(f"/jobs/{posting}")
    assert {
        "id", "title", "company", "verdict", "score", "department", "apply_url", "text",
        "evidence", "rules_version", "classified_at", "score_breakdown", "watched", "label",
    } <= set(drawer)  # fmt: skip
    assert drawer["text"] == {"title": "Backend Developer", "body": "Join us."}
    assert drawer["department"] == "R&D"
    assert drawer["apply_url"] == "https://example.test/apply"
    assert drawer["rules_version"] == "test"
    assert drawer["watched"] is False
    assert drawer["label"] is None
    breakdown = drawer["score_breakdown"]
    assert len(breakdown["factors"]) == 7
    assert all({"points", "reason"} <= set(f) for f in breakdown["factors"])


def test_unknown_posting_is_404(api: Api) -> None:
    assert api.client.get("/api/v1/jobs/987654").status_code == 404


def test_evidence_offsets_point_into_the_original_text(api: Api) -> None:
    checked = 0
    for title, body in EXAMPLE_POSTINGS:
        if "\x00" in title + body:
            continue  # the database refuses NUL characters
        posting, stored = _seed_classified(api, title, body)
        drawer = api.get(f"/jobs/{posting}")
        assert len(drawer["evidence"]) == len(stored)
        for item, source in zip(drawer["evidence"], stored, strict=True):
            assert item["fact"] == source["fact"]
            assert item["field"] == source["field"]
            assert item["text"] == source["text"]
            start, end = item["start"], item["end"]
            assert start is not None
            assert end is not None
            original = drawer["text"][item["field"]]
            assert 0 <= start < end <= len(original)
            assert source["text"] in normalise(original[start:end]), (title, body, item)
            checked += 1
    assert checked > 10


def test_gendered_slash_form_is_highlighted_whole(api: Api) -> None:
    title = "מפתח/ת Backend"
    posting, stored = _seed_classified(api, title, "")
    drawer = api.get(f"/jobs/{posting}")
    assert stored
    for item in drawer["evidence"]:
        if item["field"] == "title" and item["text"].startswith("מפתח"):
            assert title[item["start"] : item["end"]].startswith("מפתח/ת")
            return
    pytest.skip("rules produced no title evidence for the slash form")


def test_evidence_that_cannot_be_mapped_has_null_offsets_and_is_logged(
    api: Api, caplog: pytest.LogCaptureFixture
) -> None:
    company = api.seed.company()
    board = api.seed.board(company)
    secret = "SECRET-BODY-TEXT"
    posting = api.seed.posting(company, board_id=board, title="Dev", body=secret)
    api.seed.facts(
        posting,
        evidence=[
            {"fact": "seniority", "field": "body", "start": 900, "end": 905, "text": "zzzzz"}
        ],
    )
    with caplog.at_level(logging.WARNING):
        drawer = api.get(f"/jobs/{posting}")
    (item,) = drawer["evidence"]
    assert item["start"] is None
    assert item["end"] is None
    assert item["text"] == "zzzzz"
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert any(str(posting) in r.getMessage() for r in warnings)
    assert all(secret not in r.getMessage() for r in caplog.records)


def test_breakdown_total_rounds_half_up_to_the_score_at_the_same_as_of(api: Api) -> None:
    for title, body in EXAMPLE_POSTINGS[:6]:
        _seed_classified(api, title, body)
    page = api.jobs(tab="all", limit=100)
    assert page["items"]
    for row in page["items"]:
        drawer = api.get(f"/jobs/{row['id']}", as_of=page["as_of"])
        assert datetime.fromisoformat(drawer["as_of"]) == datetime.fromisoformat(page["as_of"])
        total = drawer["score_breakdown"]["total"]
        assert drawer["score"] == math.floor(total + 0.5)
        assert row["score"] == drawer["score"]


def test_drawer_returns_an_as_of_by_default(api: Api) -> None:
    company = api.seed.company()
    posting = api.seed.posting(company, board_id=api.seed.board(company))
    moment = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    api.pin(moment)
    assert datetime.fromisoformat(api.get(f"/jobs/{posting}")["as_of"]) == moment


def test_evidence_whose_text_no_longer_matches_has_null_offsets(
    api: Api, caplog: pytest.LogCaptureFixture
) -> None:
    company = api.seed.company()
    posting = api.seed.posting(
        company, board_id=api.seed.board(company), title="Dev", body="changed text now"
    )
    api.seed.facts(
        posting,
        evidence=[{"fact": "seniority", "field": "body", "start": 0, "end": 7, "text": "old txt"}],
    )
    with caplog.at_level(logging.WARNING):
        drawer = api.get(f"/jobs/{posting}")
    (item,) = drawer["evidence"]
    assert item["start"] is None
    assert item["end"] is None
    assert any(str(posting) in r.getMessage() for r in caplog.records)


def test_posting_without_facts_has_null_facts_in_the_drawer(api: Api) -> None:
    company = api.seed.company()
    posting = api.seed.posting(company, board_id=api.seed.board(company))
    drawer = api.get(f"/jobs/{posting}")
    assert drawer["facts_missing"] is True
    assert drawer["evidence"] == []
    assert drawer["verdict"] == "unknown"


def test_drawer_shows_the_users_own_watch_and_label_only(api: Api) -> None:
    company = api.seed.company()
    posting = api.seed.posting(company, board_id=api.seed.board(company))
    api.seed.facts(posting)
    other = api.seed.other_user()
    api.seed.watch_posting(other, posting)
    api.seed.label(other, posting, "unfit", "qa")
    drawer = api.get(f"/jobs/{posting}")
    assert drawer["watched"] is False
    assert drawer["label"] is None
    api.seed.watch_posting(api.user_id, posting)
    api.seed.label(api.user_id, posting, "fit", "backend", 1)
    drawer = api.get(f"/jobs/{posting}")
    assert drawer["watched"] is True
    assert drawer["label"]["verdict"] == "fit"
    assert drawer["label"]["role_family"] == "backend"
