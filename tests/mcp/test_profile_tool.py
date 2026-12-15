"""The MCP search shows verdicts for the stored profile of the user, not the default one."""

import pytest

from tests.mcp.conftest import Mcp

pytestmark = pytest.mark.integration


def _seed(env: Mcp) -> tuple[int, int]:
    company = env.seed.company("Acme")
    senior = env.seed.posting(company, title="Senior Backend Engineer")
    env.seed.facts(senior, role_family="backend", seniority="senior")
    entry = env.seed.posting(company, title="Junior Backend Engineer")
    env.seed.facts(entry, role_family="backend", seniority="entry")
    return senior, entry


def _verdicts(env: Mcp, **arguments: object) -> dict[str, str]:
    result = env.ok("search_postings", **arguments)
    return {p["title"]: p["verdict"] for p in result["postings"]}


def _store(env: Mcp, families: str, levels: str, min_years: int, max_years: str) -> None:
    env.seed.run(
        "INSERT INTO core.user_profile (user_id, target_families, seniority, min_years, max_years) "
        f"VALUES (:u, {families}, {levels}, :m, {max_years})",
        u=env.user_id,
        m=min_years,
    )


def test_without_a_stored_profile_the_default_applies(mcp_env: Mcp) -> None:
    _seed(mcp_env)
    assert _verdicts(mcp_env) == {
        "Senior Backend Engineer": "unfit",
        "Junior Backend Engineer": "fit",
    }


def test_a_stored_profile_changes_the_verdicts_and_the_verdict_filter(mcp_env: Mcp) -> None:
    _seed(mcp_env)
    # The server was created before the row exists: the profile is read on each call.
    _store(mcp_env, "ARRAY['backend']", "ARRAY['senior']", 0, "NULL")
    assert _verdicts(mcp_env) == {
        "Senior Backend Engineer": "fit",
        "Junior Backend Engineer": "unfit",
    }
    fit = mcp_env.ok("search_postings", verdict="fit")
    assert [p["title"] for p in fit["postings"]] == ["Senior Backend Engineer"]
    assert fit["total"] == 1
    unfit = mcp_env.ok("search_postings", verdict="unfit")
    assert [p["title"] for p in unfit["postings"]] == ["Junior Backend Engineer"]


def test_a_stored_profile_changes_which_families_are_fit(mcp_env: Mcp) -> None:
    company = mcp_env.seed.company("Acme")
    posting = mcp_env.seed.posting(company, title="QA Engineer")
    mcp_env.seed.facts(posting, role_family="qa", seniority="entry")
    assert _verdicts(mcp_env) == {"QA Engineer": "unfit"}
    _store(mcp_env, "ARRAY['qa']", "ARRAY['entry']", 0, "2")
    assert _verdicts(mcp_env) == {"QA Engineer": "fit"}


def test_a_profile_of_another_user_does_not_apply(mcp_env: Mcp) -> None:
    _seed(mcp_env)
    other = mcp_env.seed.other_user()
    mcp_env.seed.run(
        "INSERT INTO core.user_profile (user_id, target_families, seniority) "
        "VALUES (:u, ARRAY['backend'], ARRAY['senior'])",
        u=other,
    )
    assert _verdicts(mcp_env)["Senior Backend Engineer"] == "unfit"
