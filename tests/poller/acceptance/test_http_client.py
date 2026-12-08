"""The polite HTTP client: pauses, ETags, size cap, errors, redirects, privacy."""

import logging
import re
from collections.abc import Iterator

import httpx
import pytest

from job_radar.poller.api import FetchResult, HttpSettings, PoliteClient
from job_radar.postings.api import PollResponse
from tests.poller.acceptance.support import SECRET, FakeTime, Site, make_client

A = "https://one.example.test/jobs"
B = "https://two.example.test/jobs"


# ---------------------------------------------------------------- basics


def test_default_settings() -> None:
    settings = HttpSettings()
    assert settings.timeout_s == 20
    assert settings.min_interval_s == 1.0
    assert settings.max_bytes == 20_000_000
    assert re.fullmatch(r"job-radar/\S+", settings.user_agent)


def test_get_returns_status_and_body(site: Site) -> None:
    site.add(A, content=b'{"ok": true}')
    with make_client(site) as client:
        result = client.get(A)
    assert result.status == 200
    assert result.body == b'{"ok": true}'
    assert result.error is None
    assert result.etag is None


def test_user_agent_is_generic_and_sent(site: Site) -> None:
    site.add(A, content=b"x")
    with make_client(site) as client:
        client.get(A)
    agent = site.requests[0].headers["user-agent"]
    assert re.fullmatch(r"job-radar/\S+", agent)
    assert "@" not in agent


def test_custom_user_agent_is_used(site: Site) -> None:
    site.add(A, content=b"x")
    with make_client(site, user_agent="job-radar/9.9") as client:
        client.get(A)
    assert site.requests[0].headers["user-agent"] == "job-radar/9.9"


def test_client_is_a_context_manager_and_closes(site: Site) -> None:
    site.add(A, content=b"x")
    client = make_client(site)
    with client as entered:
        assert entered is client
        assert entered.get(A).status == 200
    client.close()  # closing again must not blow up


def test_not_found_is_a_result_not_an_exception(site: Site) -> None:
    site.add(A, status=404, content=b"gone")
    with make_client(site) as client:
        result = client.get(A)
    assert result.status == 404
    assert result.error is None


# ---------------------------------------------------------------- pacing


def test_second_request_to_same_host_waits_the_minimum_interval(
    site: Site, clock: FakeTime
) -> None:
    site.add(A, content=b"x")
    with make_client(site, clock) as client:
        client.get(A)
        assert clock.sleeps == []
        client.get(A)
    assert len(clock.sleeps) == 1
    assert clock.sleeps[0] == pytest.approx(1.0, abs=0.01)


def test_wait_is_only_the_remaining_part_of_the_interval(site: Site, clock: FakeTime) -> None:
    site.add(A, content=b"x")
    with make_client(site, clock) as client:
        client.get(A)
        clock.advance(0.4)
        client.get(A)
    assert len(clock.sleeps) == 1
    assert clock.sleeps[0] == pytest.approx(0.6, abs=0.01)


def test_no_wait_when_the_interval_has_already_passed(site: Site, clock: FakeTime) -> None:
    site.add(A, content=b"x")
    with make_client(site, clock) as client:
        client.get(A)
        clock.advance(1.5)
        client.get(A)
    assert clock.sleeps == []


def test_different_hosts_do_not_wait_for_each_other(site: Site, clock: FakeTime) -> None:
    site.add(A, content=b"x")
    site.add(B, content=b"y")
    with make_client(site, clock) as client:
        client.get(A)
        client.get(B)
    assert clock.sleeps == []


def test_each_host_keeps_its_own_timer(site: Site, clock: FakeTime) -> None:
    site.add(A, content=b"x")
    site.add(B, content=b"y")
    with make_client(site, clock) as client:
        client.get(A)
        client.get(B)
        client.get(A)
        client.get(B)
    # A waits for its own timer; by then B's timer has run out as well.
    assert len(clock.sleeps) == 1
    assert clock.sleeps[0] == pytest.approx(1.0, abs=0.01)


def test_interval_comes_from_settings(site: Site, clock: FakeTime) -> None:
    site.add(A, content=b"x")
    with make_client(site, clock, min_interval_s=2.5) as client:
        client.get(A)
        client.get(A)
    assert clock.sleeps[0] == pytest.approx(2.5, abs=0.01)


def test_three_requests_to_one_host_are_each_spaced(site: Site, clock: FakeTime) -> None:
    site.add(A, content=b"x")
    with make_client(site, clock) as client:
        for _ in range(3):
            client.get(A)
    assert len(clock.sleeps) == 2
    assert sum(clock.sleeps) == pytest.approx(2.0, abs=0.05)


def test_query_string_does_not_make_a_different_host(site: Site, clock: FakeTime) -> None:
    site.add(A, content=b"x")
    with make_client(site, clock) as client:
        client.get(A + "?page=1")
        client.get(A + "?page=2")
    assert len(clock.sleeps) == 1


# ---------------------------------------------------------------- etag


def test_etag_is_sent_as_if_none_match(site: Site) -> None:
    site.add(A, content=b"x")
    with make_client(site) as client:
        client.get(A, etag='"v1"')
    assert site.requests[0].headers["if-none-match"] == '"v1"'


def test_no_if_none_match_without_etag(site: Site) -> None:
    site.add(A, content=b"x")
    with make_client(site) as client:
        client.get(A)
    assert "if-none-match" not in site.requests[0].headers


def test_etag_header_of_the_response_is_returned(site: Site) -> None:
    site.add(A, content=b"x", headers={"ETag": '"v2"'})
    with make_client(site) as client:
        result = client.get(A)
    assert result.etag == '"v2"'


def test_not_modified_has_no_body(site: Site) -> None:
    site.add(A, status=304, headers={"ETag": '"v1"'})
    with make_client(site) as client:
        result = client.get(A, etag='"v1"')
    assert result.status == 304
    assert result.body is None
    assert result.error is None


# ---------------------------------------------------------------- size cap


def test_body_over_the_cap_is_dropped(site: Site) -> None:
    site.add(A, content=b"x" * 101)
    with make_client(site, max_bytes=100) as client:
        result = client.get(A)
    assert result.status == 200
    assert result.body is None
    assert result.error == "response too large"


def test_body_exactly_at_the_cap_is_kept(site: Site) -> None:
    site.add(A, content=b"x" * 100)
    with make_client(site, max_bytes=100) as client:
        result = client.get(A)
    assert result.body == b"x" * 100
    assert result.error is None


def test_cap_applies_to_a_body_without_content_length() -> None:
    def chunks() -> Iterator[bytes]:
        for _ in range(50):
            yield b"y" * 10

    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=chunks()))
    with make_client(transport, max_bytes=100) as client:
        result = client.get(A)
    assert result.body is None
    assert result.error == "response too large"


def test_cap_stops_reading_early() -> None:
    read = []

    def chunks() -> Iterator[bytes]:
        for index in range(1000):
            read.append(index)
            yield b"z" * 100

    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=chunks()))
    with make_client(transport, max_bytes=250) as client:
        result = client.get(A)
    assert result.error == "response too large"
    assert len(read) < 1000


# ---------------------------------------------------------------- failures


def test_timeout_gives_no_status_and_never_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with make_client(httpx.MockTransport(handler)) as client:
        result = client.get(A)
    assert result.status is None
    assert result.body is None
    assert result.error


def test_connection_error_gives_no_status_and_never_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("name resolution failed")

    with make_client(httpx.MockTransport(handler)) as client:
        result = client.get(A)
    assert result.status is None
    assert result.error


def test_errors_are_not_retried(site: Site) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ConnectError("refused")

    with make_client(httpx.MockTransport(handler)) as client:
        client.get(A)
    assert len(calls) == 1


def test_server_errors_are_not_retried(site: Site) -> None:
    site.add(A, status=500, content=b"boom")
    with make_client(site) as client:
        result = client.get(A)
    assert result.status == 500
    assert len(site.requests) == 1


def test_error_message_has_no_query_string() -> None:
    url = f"{A}?token={SECRET}&details=true"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    with make_client(httpx.MockTransport(handler)) as client:
        result = client.get(url)
    assert result.status is None
    assert SECRET not in (result.error or "")
    assert "token=" not in (result.error or "")


# ---------------------------------------------------------------- redirects


def test_redirect_is_followed(site: Site) -> None:
    site.add(A, status=302, headers={"Location": B})
    site.add(B, content=b"final")
    with make_client(site) as client:
        result = client.get(A)
    assert result.status == 200
    assert result.body == b"final"
    assert len(site.requests) == 2


def test_user_agent_is_sent_on_every_redirect_hop(site: Site) -> None:
    site.add(A, status=301, headers={"Location": B})
    site.add(B, content=b"final")
    with make_client(site) as client:
        client.get(A)
    assert {r.headers["user-agent"] for r in site.requests} == {
        site.requests[0].headers["user-agent"]
    }
    assert site.requests[0].headers["user-agent"].startswith("job-radar/")


def test_redirect_loop_ends_as_an_error_not_an_exception(site: Site) -> None:
    site.add(A, status=302, headers={"Location": A})
    with make_client(site) as client:
        result = client.get(A)
    assert result.status is None
    assert result.error
    assert len(site.requests) <= 7


# ---------------------------------------------------------------- poll response


def test_to_poll_response_maps_every_field() -> None:
    result = FetchResult(status=200, body=b"data", etag='"e"', error=None)
    assert result.to_poll_response() == PollResponse(200, body=b"data", etag='"e"', error=None)


def test_to_poll_response_for_not_modified() -> None:
    assert FetchResult(304, None, '"e"', None).to_poll_response() == PollResponse(
        304, body=None, etag='"e"', error=None
    )


def test_to_poll_response_for_a_failed_fetch() -> None:
    response = FetchResult(None, None, None, "timed out").to_poll_response()
    assert response == PollResponse(None, body=None, etag=None, error="timed out")


def test_to_poll_response_for_too_large() -> None:
    response = FetchResult(200, None, None, "response too large").to_poll_response()
    assert response.http_status == 200
    assert response.body is None
    assert response.error == "response too large"


# ---------------------------------------------------------------- logging


def test_logs_never_contain_the_query_string(site: Site, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    url = f"{A}?token={SECRET}&details=true"
    site.add(A, content=b"x")
    with make_client(site) as client:
        client.get(url)
        client.get(url)
    assert SECRET not in caplog.text
    assert "details=true" not in caplog.text


def test_logs_of_a_failed_request_never_contain_the_query_string(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    with make_client(httpx.MockTransport(handler)) as client:
        client.get(f"{A}?token={SECRET}")
    assert SECRET not in caplog.text


def test_client_type_is_exported() -> None:
    assert isinstance(make_client(httpx.MockTransport(lambda r: httpx.Response(200))), PoliteClient)
