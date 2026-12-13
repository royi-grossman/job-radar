"""One company.changed event per created, changed or deleted company."""

from collections import Counter

import pytest

from tests.companies.acceptance.support import CATEGORY, Env, Upstream, at, company, number

pytestmark = pytest.mark.integration

A, B, C, D = (number(i) for i in (1, 2, 3, 4))


def company_ids(env: Env, *numbers: str) -> list[str]:
    return [str(env.company(num)["id"]) for num in numbers]


def test_first_sync_writes_one_event_per_created_company(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme"))
    upstream.put(B, company("Zebra"))
    upstream.put(C, b"broken")
    upstream.commit()

    env.sync()

    assert sorted(env.event_keys()) == sorted(company_ids(env, A, B))
    for event in env.events():
        assert event["payload"]["company_id"] == int(event["key"])


def test_a_modified_company_gets_one_event_and_unchanged_ones_none(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", categoryId=CATEGORY["Old"]))
    upstream.put(B, company("Zebra"))
    upstream.commit("first")
    env.sync(at(0))
    before = len(env.events())
    upstream.put(A, company("Acme", categoryId=CATEGORY["New"]))
    upstream.commit("edit")

    env.sync(at(1))

    new_keys = env.event_keys()[before:]
    assert new_keys == company_ids(env, A)


def test_several_commits_to_one_company_between_syncs_give_one_event(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", categoryId=CATEGORY["One"]))
    upstream.commit("first")
    env.sync(at(0))
    before = len(env.events())
    for category in ("Two", "Three", "Four"):
        upstream.put(A, company("Acme", categoryId=CATEGORY[category]))
        upstream.commit(category)

    env.sync(at(1))

    assert len(env.events()) == before + 1


def test_a_deleted_company_gets_one_event(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme"))
    upstream.put(B, company("Zebra"))
    upstream.commit("first")
    env.sync(at(0))
    before = len(env.events())
    upstream.delete(f"companies/{A}.json")
    upstream.commit("delete")

    env.sync(at(1))

    assert env.event_keys()[before:] == company_ids(env, A)


def test_a_mixed_incremental_sync_writes_exactly_one_event_per_affected_company(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme"))
    upstream.put(B, company("Zebra", categoryId=CATEGORY["Old"]))
    upstream.put(C, company("Gone Inc"))
    upstream.commit("first")
    env.sync(at(0))
    before = len(env.events())
    upstream.put(D, company("Brand New"))
    upstream.put(B, company("Zebra", categoryId=CATEGORY["New"]))
    upstream.delete(f"companies/{C}.json")
    upstream.put_raw("companies/notes.txt", b"hello")
    upstream.commit("changes")

    env.sync(at(1))

    new_keys = env.event_keys()[before:]
    assert Counter(new_keys) == Counter(company_ids(env, D, B, C))


def test_a_sync_with_nothing_to_do_writes_no_events(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme"))
    upstream.commit()
    env.sync(at(0))
    before = env.events()

    env.sync(at(1))

    assert env.events() == before
