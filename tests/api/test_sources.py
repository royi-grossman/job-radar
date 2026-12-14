"""The sources screen: health per hiring system, recent runs and event counts."""

from datetime import timedelta

import pytest

from tests.api.support import Api, now

pytestmark = pytest.mark.integration

KEYS = ["greenhouse", "comeet", "lever", "techmap"]


def test_an_empty_database_lists_every_source_with_zeros(api: Api) -> None:
    body = api.get("/sources")
    assert [s["key"] for s in body["sources"]] == KEYS
    for source in body["sources"]:
        assert source == {
            "key": source["key"],
            "boards": {},
            "postings_open": 0,
            "postings_israel": 0,
            "runs": 0,
            "failures": 0,
            "last_run_at": None,
            "last_ok_at": None,
            "last_error": None,
            "items_new": 0,
        }
    assert body["recent_runs"] == []
    assert all(e["waiting"] == 0 and e["sent"] == 0 for e in body["events"])


def test_counts_per_source(api: Api) -> None:
    acme = api.seed.company("Acme")
    gh_ok = api.seed.board(acme, "greenhouse")
    gh_pending = api.seed.board(acme, "greenhouse", status="pending_review")
    lever = api.seed.board(api.seed.company("Lever Co"), "lever", status="unhealthy")
    api.seed.posting(acme, board_id=gh_ok)
    api.seed.posting(acme, board_id=gh_ok, in_israel=False)
    api.seed.posting(acme, board_id=gh_ok, closed=True)
    api.seed.posting(acme, board_id=lever)
    base = now()
    api.seed.source_run(gh_ok, base - timedelta(hours=3), "ok", items_new=4)
    api.seed.source_run(gh_ok, base - timedelta(hours=2), "not_modified")
    api.seed.source_run(
        gh_ok, base - timedelta(hours=1), "failed", error="HTTP 500", http_status=500
    )
    api.seed.source_run(lever, base - timedelta(days=9), "ok", items_new=100)
    api.seed.source_run(lever, base - timedelta(days=8), "blocked", error="HTTP 429")
    assert gh_pending
    sources = {s["key"]: s for s in api.get("/sources")["sources"]}
    gh = sources["greenhouse"]
    assert gh["boards"] == {"ok": 1, "pending_review": 1}
    assert (gh["postings_open"], gh["postings_israel"]) == (2, 1)
    assert (gh["runs"], gh["failures"], gh["items_new"]) == (3, 1, 4)
    assert gh["last_error"] == "HTTP 500"
    assert gh["last_ok_at"] is not None
    assert gh["last_run_at"] > gh["last_ok_at"]
    lv = sources["lever"]
    assert lv["boards"] == {"unhealthy": 1}
    assert (lv["postings_open"], lv["postings_israel"]) == (1, 1)
    # Older than a week: not counted, and its error no longer shown.
    assert (lv["runs"], lv["failures"], lv["items_new"], lv["last_error"]) == (0, 0, 0, None)
    assert lv["last_run_at"] is not None
    assert sources["comeet"]["runs"] == 0


def test_the_company_dataset_counts_its_own_runs(api: Api) -> None:
    api.seed.dataset_run(now() - timedelta(hours=5), "ok")
    api.seed.dataset_run(now() - timedelta(hours=1), "failed", error="git failed")
    dataset = {s["key"]: s for s in api.get("/sources")["sources"]}["techmap"]
    assert (dataset["runs"], dataset["failures"]) == (2, 1)
    assert dataset["last_error"] == "git failed"
    assert dataset["boards"] == {}
    run = api.get("/sources")["recent_runs"][0]
    assert (run["source"], run["company_name"], run["status"]) == ("techmap", None, "failed")


def test_recent_runs_are_the_last_thirty_newest_first(api: Api) -> None:
    company = api.seed.company("Acme")
    board = api.seed.board(company)
    base = now()
    for i in range(35):
        api.seed.source_run(board, base - timedelta(minutes=i), "ok", items_new=i)
    runs = api.get("/sources")["recent_runs"]
    assert len(runs) == 30
    assert [r["items_new"] for r in runs] == list(range(30))
    assert set(runs[0]) == {
        "id",
        "source",
        "company_name",
        "status",
        "http_status",
        "items_new",
        "started_at",
        "duration_ms",
        "error",
    }
    assert runs[0]["company_name"] == "Acme"
    assert runs[0]["source"] == "greenhouse"


def test_a_run_shows_its_duration_and_a_running_one_has_none(api: Api) -> None:
    board = api.seed.board(api.seed.company("Acme"))
    api.seed.source_run(board, now() - timedelta(minutes=5), "ok", duration_ms=1250)
    api.seed.source_run(board, now() - timedelta(minutes=1), "running", duration_ms=None)
    first, second = api.get("/sources")["recent_runs"]
    assert first["duration_ms"] is None
    assert second["duration_ms"] == 1250


def test_run_errors_never_show_a_token(api: Api) -> None:
    board = api.seed.board(api.seed.company("Acme"), "comeet")
    secret = "SECRET-TOKEN-123"
    api.seed.source_run(
        board,
        now(),
        "failed",
        error=f"GET https://www.comeet.com/careers-api/2.0/x?token={secret}&details=true: 500",
    )
    text = api.client.get("/api/v1/sources").text
    assert secret not in text
    assert "token=***" in text


def test_a_long_error_is_cut(api: Api) -> None:
    board = api.seed.board(api.seed.company("Acme"))
    api.seed.source_run(board, now(), "failed", error="x" * 5000)
    [run] = api.get("/sources")["recent_runs"]
    assert len(run["error"]) <= 300


def test_event_counts_per_topic(api: Api) -> None:
    for _ in range(2):
        api.seed.outbox("posting.discovered")
    api.seed.outbox("posting.discovered", sent=True)
    api.seed.outbox("source.run", sent=True)
    events = {e["topic"]: e for e in api.get("/sources")["events"]}
    assert events["posting.discovered"] == {"topic": "posting.discovered", "waiting": 2, "sent": 1}
    assert events["source.run"]["sent"] == 1
    assert events["company.changed"] == {"topic": "company.changed", "waiting": 0, "sent": 0}
