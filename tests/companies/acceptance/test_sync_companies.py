"""Storing companies: source rows, golden rows, change log, run row, cursor."""

import json

import pytest

from job_radar.feeds.api import Ats
from tests.companies.acceptance.support import CATEGORY, NOW, Env, Upstream, at, company, number

pytestmark = pytest.mark.integration

A, B, C, D, E = (number(i) for i in (1, 2, 3, 4, 5))


def seed(upstream: Upstream) -> str:
    upstream.put(
        A,
        company(
            "Acme Robotics",
            categoryId=CATEGORY["Robotics"],
            size="m",
            websiteUrl="https://www.Acme-Robotics.example.com/x",
            careersUrl="https://acme-robotics.example.com/careers",
            isActive=True,
            description="Invented robots.",
        ),
    )
    upstream.put(B, company("Zebra Labs", size="xl", isActive=False))
    upstream.put(C, company('אקמי מעבדות בע"מ', size="huge"))
    return upstream.commit("first")


def test_first_sync_stores_one_golden_company_per_file(env: Env, upstream: Upstream) -> None:
    head = seed(upstream)

    summary = env.sync(NOW)

    assert (summary.created, summary.changed, summary.unchanged) == (3, 0, 0)
    assert (summary.deleted, summary.invalid) == (0, 0)
    assert summary.full is True
    assert summary.head == head
    assert env.count("core.company") == 3
    acme = env.company(A)
    assert acme["name"] == "Acme Robotics"
    assert acme["category"] == "Robotics"
    assert acme["size"] == "m"
    assert acme["domain"] == "acme-robotics.example.com"
    assert acme["careers_url"] == "https://acme-robotics.example.com/careers"
    assert acme["is_active"] is True
    assert acme["first_seen_at"] == NOW
    assert acme["updated_at"] == NOW
    zebra = env.company(B)
    assert zebra["is_active"] is False
    assert zebra["domain"] is None
    assert env.company(C)["name"] == 'אקמי מעבדות בע"מ'
    assert env.company(C)["size"] is None


def test_field_sources_name_techmap_for_every_filled_field(env: Env, upstream: Upstream) -> None:
    seed(upstream)

    env.sync()

    sources = env.company(A)["field_sources"]
    for field in ("name", "category", "size", "domain", "careers_url", "is_active"):
        assert sources[field] == "techmap"


def test_every_file_version_is_kept_as_a_current_source_row(env: Env, upstream: Upstream) -> None:
    head = seed(upstream)

    env.sync()

    rows = env.source_rows(A)
    assert len(rows) == 1
    assert rows[0]["source_key"] == "techmap"
    assert rows[0]["source_ref"] == A
    assert rows[0]["version"] == head
    assert rows[0]["is_current"] is True
    assert rows[0]["company_id"] == env.company(A)["id"]
    assert rows[0]["payload"] == json.loads(
        (upstream.path / "companies" / f"{A}.json").read_text("utf-8")
    )
    assert env.count("core.company_source_row") == 3


def test_a_new_company_writes_no_change_rows(env: Env, upstream: Upstream) -> None:
    seed(upstream)

    env.sync()

    assert env.count("core.company_change") == 0


def test_the_run_is_recorded_and_the_cursor_is_the_head(env: Env, upstream: Upstream) -> None:
    head = seed(upstream)

    summary = env.sync(NOW)

    runs = env.runs()
    assert len(runs) == 1
    assert runs[0]["id"] == summary.run_id
    assert runs[0]["status"] == "ok"
    assert runs[0]["error"] is None
    assert runs[0]["finished_at"] is not None
    assert env.cursor() == head


def test_invalid_files_are_counted_and_skipped(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme"))
    upstream.put(B, b"this is not json")
    upstream.put(C, company(""))
    upstream.put(D, {"description": "no name"})
    upstream.put(E, [1, 2, 3])
    upstream.commit()

    summary = env.sync()

    assert summary.invalid == 4
    assert summary.created == 1
    assert env.count("core.company") == 1
    assert env.count("core.company_source_row") == 1
    assert len(env.events()) == 1
    assert env.runs()[0]["status"] == "ok"


def test_files_that_are_not_company_json_files_are_ignored(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme"))
    upstream.put_raw("companies/notes.txt", b"hello")
    upstream.put_raw("README.md", b"# about")
    upstream.put_raw("other/000000009.json", b'{"name": "Elsewhere"}')
    upstream.commit()

    summary = env.sync()

    assert summary.created == 1
    assert summary.invalid == 0
    assert env.count("core.company") == 1


def test_a_second_sync_of_the_same_head_changes_nothing(env: Env, upstream: Upstream) -> None:
    head = seed(upstream)
    env.sync(at(0))
    before = env.snapshot()

    summary = env.sync(at(1))

    assert summary.head == head
    assert summary.full is False
    assert (summary.created, summary.changed, summary.deleted, summary.invalid) == (0, 0, 0, 0)
    assert env.snapshot() == before
    assert env.cursor() == head
    assert len(env.runs()) == 2
    assert env.runs()[1]["status"] == "ok"


def test_a_file_with_the_same_content_in_new_formatting_is_unchanged(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, {"name": "Acme", "categoryId": 1, "size": "m"})
    upstream.commit("first")
    env.sync(at(0))
    before = env.snapshot()
    upstream.put_raw(
        f"companies/{A}.json",
        json.dumps({"size": "m", "categoryId": 1, "name": "Acme"}, indent=4).encode(),
    )
    head = upstream.commit("reformat")

    summary = env.sync(at(1))

    assert (summary.unchanged, summary.created, summary.changed) == (1, 0, 0)
    assert env.snapshot() == before
    assert env.cursor() == head


def test_a_modified_file_supersedes_the_source_row_and_logs_each_changed_field(
    env: Env, upstream: Upstream
) -> None:
    first = seed(upstream)
    env.sync(at(0))
    upstream.put(
        A,
        company(
            "Acme Robotics Group",
            categoryId=CATEGORY["Automation"],
            size="l",
            websiteUrl="https://acme-group.example.org",
            careersUrl="https://acme-group.example.org/jobs",
            isActive=False,
            description="Invented robots.",
        ),
    )
    second = upstream.commit("edit")

    summary = env.sync(at(1))

    assert (summary.changed, summary.created, summary.unchanged) == (1, 0, 0)
    row = env.company(A)
    assert row["name"] == "Acme Robotics Group"
    assert row["category"] == "Automation"
    assert row["size"] == "l"
    assert row["domain"] == "acme-group.example.org"
    assert row["careers_url"] == "https://acme-group.example.org/jobs"
    assert row["is_active"] is False
    assert row["first_seen_at"] == at(0)
    assert row["updated_at"] == at(1)
    rows = env.source_rows(A)
    assert [(r["version"], r["is_current"]) for r in rows] == [(first, False), (second, True)]
    changes = {c["field"]: c for c in env.changes(A)}
    assert set(changes) == {"name", "category", "size", "domain", "careers_url", "is_active"}
    assert len(env.changes(A)) == 6
    assert changes["name"]["old_value"] == "Acme Robotics"
    assert changes["name"]["new_value"] == "Acme Robotics Group"
    assert changes["size"]["old_value"] == "m"
    assert changes["size"]["new_value"] == "l"
    assert changes["is_active"]["old_value"].lower() == "true"
    assert changes["is_active"]["new_value"].lower() == "false"
    assert {c["source_key"] for c in changes.values()} == {"techmap"}


def test_a_change_to_a_field_we_do_not_store_makes_a_new_version_but_no_change_rows(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", description="old text"))
    upstream.commit("first")
    env.sync(at(0))
    upstream.put(A, company("Acme", description="new text"))
    upstream.commit("edit")

    before_events = len(env.events())
    summary = env.sync(at(1))

    assert (summary.changed, summary.unchanged) == (0, 1)
    assert len(env.events()) == before_events
    assert env.company(A)["updated_at"] == at(0)
    assert env.count("core.company_change") == 0
    assert [r["is_current"] for r in env.source_rows(A)] == [False, True]
    assert env.source_rows(A)[1]["payload"]["description"] == "new text"
    assert env.count("core.company") == 1


def test_only_the_changed_field_is_logged(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme", categoryId=CATEGORY["Robotics"], size="m"))
    upstream.commit("first")
    env.sync(at(0))
    upstream.put(A, company("Acme", categoryId=CATEGORY["Robotics"], size="s"))
    upstream.commit("edit")

    env.sync(at(1))

    assert [c["field"] for c in env.changes(A)] == ["size"]


def test_a_modified_file_that_becomes_invalid_leaves_the_company_as_it_was(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", categoryId=CATEGORY["Robotics"]))
    upstream.commit("first")
    env.sync(at(0))
    before = env.snapshot()
    upstream.put(A, b"{broken")
    upstream.commit("break")

    summary = env.sync(at(1))

    assert summary.invalid == 1
    assert summary.changed == 0
    assert env.snapshot() == before
    assert env.runs()[1]["status"] == "ok"


def test_added_modified_deleted_renamed_and_non_json_files_in_one_incremental_sync(
    env: Env, upstream: Upstream
) -> None:
    body = company("Renamed Co", description="x " * 200)
    upstream.put(A, company("Acme"))
    upstream.put(B, company("Zebra Labs", categoryId=CATEGORY["Old"]))
    upstream.put(C, company("Gone Inc"))
    upstream.put(D, body)
    first = upstream.commit("first")
    env.sync(at(0))
    upstream.put(E, company("Brand New"))  # added
    upstream.put(B, company("Zebra Labs", categoryId=CATEGORY["New"]))  # modified
    upstream.delete(f"companies/{C}.json")  # deleted
    upstream.rename(D, number(6))  # renamed
    upstream.put_raw("companies/notes.txt", b"hello")  # non-json
    head = upstream.commit("changes")

    summary = env.sync(at(1))

    assert summary.head == head
    assert summary.full is False
    assert summary.created == 2  # the added file and the new name of the renamed one
    assert summary.changed == 1
    assert summary.deleted == 2  # the deleted file and the old name of the renamed one
    assert summary.unchanged == 0
    assert summary.invalid == 0
    assert env.cursor() == head
    assert env.company(E)["name"] == "Brand New"
    assert env.company(number(6))["name"] == "Renamed Co"
    assert env.company(B)["category"] == "New"
    assert env.company(A)["is_active"] is None  # untouched
    for gone in (C, D):
        assert env.company(gone)["is_active"] is False
        assert [r["is_current"] for r in env.source_rows(gone)] == [False]
    assert env.source_rows(A)[0]["version"] == first
    assert env.count("core.company") == 6


def test_a_deleted_file_deactivates_the_company_and_logs_it(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme", isActive=True))
    upstream.commit("first")
    env.sync(at(0))
    upstream.delete(f"companies/{A}.json")
    upstream.commit("delete")

    summary = env.sync(at(1))

    assert summary.deleted == 1
    row = env.company(A)
    assert row["is_active"] is False
    assert row["name"] == "Acme"
    assert row["updated_at"] == at(1)
    changes = env.changes(A)
    assert [c["field"] for c in changes] == ["is_active"]
    assert changes[0]["old_value"].lower() == "true"
    assert changes[0]["new_value"].lower() == "false"
    assert changes[0]["source_key"] == "techmap"
    assert env.source_rows(A)[0]["is_current"] is False


def test_a_deleted_file_that_was_never_stored_is_not_a_problem(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme"))
    upstream.put(B, b"not json")
    upstream.commit("first")
    env.sync(at(0))
    upstream.delete(f"companies/{B}.json")
    head = upstream.commit("delete")

    summary = env.sync(at(1))

    assert summary.deleted == 0
    assert not env.has_company(B)
    assert env.count("core.company") == 1
    assert env.cursor() == head
    assert env.runs()[1]["status"] == "ok"


def test_replaying_from_an_older_cursor_is_a_no_op(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme", categoryId=CATEGORY["Old"]))
    upstream.put(B, company("Zebra Labs", boards="x"))
    upstream.put(C, company("Gone Inc"))
    first = upstream.commit("first")
    env.sync(at(0))
    upstream.put(A, company("Acme", categoryId=CATEGORY["New"], greenhouseId="acmegh"))
    upstream.put(D, company("Brand New"))
    upstream.delete(f"companies/{C}.json")
    head = upstream.commit("changes")
    env.sync(at(1))
    before = env.snapshot()
    env.set_cursor(first)  # as if the cursor write had been lost in a crash

    summary = env.sync(at(2))

    assert summary.head == head
    assert (summary.created, summary.changed, summary.boards_created) == (0, 0, 0)
    assert env.snapshot() == before
    assert env.cursor() == head


def test_replaying_a_full_read_with_no_cursor_is_a_no_op(env: Env, upstream: Upstream) -> None:
    upstream.put(A, company("Acme", greenhouseId="acmegh"))
    upstream.put(B, company("Zebra Labs"))
    upstream.commit("first")
    env.sync(at(0))
    before = env.snapshot()
    env.set_cursor(None)

    summary = env.sync(at(1))

    assert summary.full is True
    assert (summary.created, summary.changed, summary.boards_created) == (0, 0, 0)
    assert summary.unchanged == 2
    assert env.snapshot() == before


def test_a_payload_change_that_alters_only_the_board_set_counts_as_changed(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", description="same"))
    upstream.commit("first")
    env.sync(at(0))
    before_events = len(env.events())
    upstream.put(A, company("Acme", description="same", greenhouseId="acmegh"))
    upstream.commit("add board")

    summary = env.sync(at(1))

    assert (summary.changed, summary.unchanged, summary.boards_created) == (1, 0, 1)
    assert env.count("core.company_change") == 0
    assert len(env.events()) == before_events + 1


def test_a_full_read_deletes_companies_that_are_no_longer_in_the_tree(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", greenhouseId="acmegh", isActive=True))
    upstream.put(B, company("Zebra"))
    upstream.commit("first")
    env.sync(at(0))
    before_events = len(env.events())
    upstream.delete(f"companies/{A}.json")
    upstream.commit("delete")
    env.set_cursor(None)  # forces a full read

    summary = env.sync(at(1))

    assert summary.full is True
    assert summary.deleted == 1
    assert summary.unchanged == 1
    assert env.company(A)["is_active"] is False
    assert env.company(B)["name"] == "Zebra"
    assert [r["is_current"] for r in env.source_rows(A)] == [False]
    assert env.board_of(Ats.GREENHOUSE, "acmegh")["status"] == "off"
    assert env.event_keys()[before_events:] == [str(env.company(A)["id"])]
    assert [c["field"] for c in env.changes(A)] == ["is_active"]


def test_a_full_read_after_a_rewritten_history_deletes_missing_companies(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme"))
    upstream.put(B, company("Zebra"))
    upstream.commit("first")
    env.sync(at(0))
    upstream.delete(f"companies/{A}.json")
    upstream.commit("delete")
    env.set_cursor("0123456789abcdef0123456789abcdef01234567")

    summary = env.sync(at(1))

    assert summary.full is True
    assert summary.deleted == 1
    assert env.company(A)["is_active"] is False


def test_deleting_a_company_twice_does_nothing_the_second_time(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", isActive=True))
    first = upstream.commit("first")
    env.sync(at(0))
    upstream.delete(f"companies/{A}.json")
    upstream.commit("delete")
    env.sync(at(1))
    before = env.snapshot()
    env.set_cursor(first)  # the same deletion is seen again

    summary = env.sync(at(2))

    assert summary.deleted == 0
    assert env.snapshot() == before


def test_a_company_that_comes_back_takes_is_active_from_its_file(
    env: Env, upstream: Upstream
) -> None:
    upstream.put(A, company("Acme", isActive=True))
    upstream.commit("first")
    env.sync(at(0))
    upstream.delete(f"companies/{A}.json")
    upstream.commit("delete")
    env.sync(at(1))
    upstream.put(A, company("Acme", isActive=True))
    upstream.commit("back")

    summary = env.sync(at(2))

    assert summary.created + summary.changed == 1
    assert env.company(A)["is_active"] is True
    assert env.count("core.company") == 1
    assert [r["is_current"] for r in env.source_rows(A)] == [False, True]
    assert len(env.events()) == 3
