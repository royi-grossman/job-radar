"""CV similarity in the API and the MCP tools, with and without embeddings."""

from typing import Any

import pytest

from job_radar.score.api import DEFAULT_WEIGHTS
from tests.api.support import Api
from tests.embed.support import angled, axis, put_posting_embedding, put_profile_embedding
from tests.mcp.conftest import NOW, Mcp

pytestmark = pytest.mark.integration


def _cv_factor(drawer: dict[str, Any]) -> dict[str, Any]:
    (factor,) = [f for f in drawer["score_breakdown"]["factors"] if f["factor"] == "cv_match"]
    return dict(factor)


def test_with_empty_tables_the_list_and_the_drawer_work_and_say_no_cv_match_yet(api: Api) -> None:
    company = api.seed.company("Acme")
    posting = api.seed.posting(company)
    api.seed.facts(posting, "backend", "entry", 1)
    assert [r["id"] for r in api.jobs(tab="all")["items"]] == [posting]
    factor = _cv_factor(api.get(f"/jobs/{posting}"))
    assert factor["points"] == 0
    assert factor["reason"] == "no CV match yet"


def test_a_cv_without_a_posting_vector_and_the_reverse_are_both_no_match_yet(api: Api) -> None:
    company = api.seed.company("Acme")
    with_posting_only = api.seed.posting(company)
    api.seed.facts(with_posting_only, "backend", "entry", 1)
    put_posting_embedding(api.db.owner, with_posting_only, axis())
    assert _cv_factor(api.get(f"/jobs/{with_posting_only}"))["reason"] == "no CV match yet"
    put_profile_embedding(api.db.owner, api.user_id, axis())
    without_vector = api.seed.posting(company)
    api.seed.facts(without_vector, "backend", "entry", 1)
    assert _cv_factor(api.get(f"/jobs/{without_vector}"))["reason"] == "no CV match yet"


def test_the_drawer_shows_the_similarity_and_points(api: Api) -> None:
    company = api.seed.company("Acme")
    posting = api.seed.posting(company)
    api.seed.facts(posting, "backend", "entry", 1)
    put_profile_embedding(api.db.owner, api.user_id, axis())
    put_posting_embedding(api.db.owner, posting, angled(DEFAULT_WEIGHTS.cv_ceiling + 0.02))
    factor = _cv_factor(api.get(f"/jobs/{posting}"))
    assert factor["points"] == pytest.approx(DEFAULT_WEIGHTS.cv_max)
    assert factor["reason"].startswith("CV similarity")


def test_mcp_with_empty_tables_works_for_both_sorts(mcp_env: Mcp) -> None:
    company = mcp_env.seed.company("Acme")
    posting = mcp_env.seed.posting(company, title="Backend Engineer")
    mcp_env.seed.facts(posting, "backend")
    for sort in ("score", "date"):
        result = mcp_env.ok("search_postings", sort=sort)
        assert [p["title"] for p in result["postings"]] == ["Backend Engineer"]


def test_mcp_orders_by_score_with_the_cv_match(mcp_env: Mcp) -> None:
    company = mcp_env.seed.company("Acme")
    low = mcp_env.seed.posting(company, title="Low match", first_seen_at=NOW)
    high = mcp_env.seed.posting(company, title="High match", first_seen_at=NOW)
    for posting in (low, high):
        mcp_env.seed.facts(posting, "backend")
    put_profile_embedding(mcp_env.db.owner, mcp_env.user_id, axis())
    put_posting_embedding(mcp_env.db.owner, low, angled(DEFAULT_WEIGHTS.cv_floor))
    put_posting_embedding(mcp_env.db.owner, high, angled(DEFAULT_WEIGHTS.cv_ceiling))
    result = mcp_env.ok("search_postings", sort="score")
    assert [p["title"] for p in result["postings"]][:2] == ["High match", "Low match"]
    scores = {p["title"]: p["score"] for p in result["postings"]}
    assert scores["High match"] - scores["Low match"] == pytest.approx(
        DEFAULT_WEIGHTS.cv_max, abs=1
    )
