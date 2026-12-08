"""A failure in a later batch: earlier batches stay, the cursor does not move.

The failure is injected below the public interface: a trigger on ``core.company`` (created
as the database owner) refuses to store one company name. The poisoned company sorts last,
so with more than one batch of files it lands in the second batch. Dropping the trigger
afterwards lets the same sync succeed.
"""

import pytest

from tests.companies.acceptance.support import Env, Upstream, company, number

pytestmark = pytest.mark.integration

POISON = "Poison Labs"
FILES_IN_FIRST_BATCH = 500


def install_poison(env: Env) -> None:
    with env.db.owner.begin() as conn:
        conn.exec_driver_sql(
            "CREATE FUNCTION core.refuse_poison() RETURNS trigger LANGUAGE plpgsql AS $$ "
            f"BEGIN IF NEW.name = '{POISON}' THEN RAISE EXCEPTION 'refused'; END IF; "
            "RETURN NEW; END $$"
        )
        conn.exec_driver_sql(
            "CREATE TRIGGER refuse_poison BEFORE INSERT OR UPDATE ON core.company "
            "FOR EACH ROW EXECUTE FUNCTION core.refuse_poison()"
        )


def remove_poison(env: Env) -> None:
    with env.db.owner.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER refuse_poison ON core.company")


def add_many(upstream: Upstream) -> str:
    for index in range(1, FILES_IN_FIRST_BATCH + 1):
        upstream.put(number(index), company(f"Company {index}", greenhouseId=f"board{index}"))
    upstream.put(number(999_999_999), company(POISON, greenhouseId="poisonboard"))
    return upstream.commit("many")


@pytest.mark.parametrize("earlier_sync", [False, True], ids=["first-run", "after-a-good-run"])
def test_a_failure_in_the_second_batch_keeps_the_cursor_and_nothing_is_duplicated_on_retry(
    env: Env, upstream: Upstream, earlier_sync: bool
) -> None:
    old_cursor = None
    if earlier_sync:
        upstream.put(number(1_000), company("Early Bird"))
        old_cursor = upstream.commit("early")
        env.sync()
    head = add_many(upstream)
    install_poison(env)

    env.sync_expecting_failure()

    assert env.cursor() == old_cursor
    assert not any(run["status"] == "ok" for run in env.runs()[1 if earlier_sync else 0 :])
    failed = env.runs()[-1]
    assert failed["status"] == "failed"
    assert failed["error"]
    assert not env.has_company(number(999_999_999))
    # Whatever batches did commit are complete: every stored company has its version row,
    # its event and its board, and nothing half-written is left behind.
    stored = env.q(
        "SELECT company_number FROM core.company WHERE company_number <> :early",
        early=number(1_000),
    )
    assert len(stored) <= FILES_IN_FIRST_BATCH
    assert env.count("core.company_source_row") == env.count("core.company")
    assert len(env.events()) == env.count("core.company")
    assert len(set(env.event_keys())) == len(env.event_keys())
    assert env.count("core.ats_board") == len(stored)

    remove_poison(env)
    summary = env.sync()

    assert summary.head == head
    assert summary.created + summary.unchanged == FILES_IN_FIRST_BATCH + 1
    assert summary.invalid == 0
    assert env.cursor() == head
    assert env.runs()[-1]["status"] == "ok"
    expected_companies = FILES_IN_FIRST_BATCH + 1 + (1 if earlier_sync else 0)
    assert env.count("core.company") == expected_companies
    assert env.count("core.company_source_row") == expected_companies
    assert len(env.events()) == expected_companies
    assert len(set(env.event_keys())) == expected_companies
    assert env.count("core.ats_board") == FILES_IN_FIRST_BATCH + 1
