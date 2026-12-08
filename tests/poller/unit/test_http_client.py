import logging
from collections.abc import Callable, Iterator

import httpx
import pytest

from job_radar import __version__
from job_radar.poller.api import HttpSettings
from tests.poller.unit.helpers import FakeClock, make_client


def ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=b"{}")


def test_second_request_to_the_same_host_waits_out_the_interval() -> None:
    clock = FakeClock()
    client = make_client(ok, clock)
    client.get("https://a.example.com/one")
    clock.advance(0.25)
    client.get("https://a.example.com/two")
    assert clock.sleeps == [pytest.approx(0.75)]


def test_no_wait_when_the_interval_has_already_passed() -> None:
    clock = FakeClock()
    client = make_client(ok, clock)
    client.get("https://a.example.com/one")
    clock.advance(1.5)
    client.get("https://a.example.com/two")
    assert clock.sleeps == []


def test_different_hosts_do_not_wait_for_each_other() -> None:
    clock = FakeClock()
    client = make_client(ok, clock)
    client.get("https://a.example.com/")
    client.get("https://b.example.com/")
    assert clock.sleeps == []


def test_the_pause_follows_the_configured_interval() -> None:
    clock = FakeClock()
    client = make_client(ok, clock, HttpSettings(min_interval_s=3))
    client.get("https://a.example.com/")
    client.get("https://a.example.com/")
    assert clock.sleeps == [pytest.approx(3)]


def test_user_agent_is_generic_and_sent_on_every_request() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["user-agent"])
        return httpx.Response(200, content=b"x")

    make_client(handler).get("https://a.example.com/")
    assert seen == [f"job-radar/{__version__}"]


def test_etag_is_sent_as_if_none_match_and_the_response_etag_is_returned() -> None:
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("if-none-match"))
        return httpx.Response(200, content=b"[]", headers={"ETag": 'W/"abc"'})

    client = make_client(handler)
    first = client.get("https://a.example.com/")
    second = client.get("https://a.example.com/", etag='"old"')
    assert seen == [None, '"old"']
    assert (first.status, first.body, first.etag, first.error) == (200, b"[]", 'W/"abc"', None)
    assert second.etag == 'W/"abc"'


def test_not_modified_has_no_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(304, headers={"ETag": '"abc"'})

    result = make_client(handler).get("https://a.example.com/", etag='"abc"')
    poll = result.to_poll_response()
    assert (poll.http_status, poll.body, poll.etag, poll.error) == (304, None, '"abc"', None)


def test_a_body_over_the_cap_is_dropped_with_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 101)

    result = make_client(handler, settings=HttpSettings(max_bytes=100)).get(
        "https://a.example.com/"
    )
    assert (result.status, result.body, result.error) == (200, None, "response too large")


def test_a_body_exactly_at_the_cap_is_kept() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 100)

    result = make_client(handler, settings=HttpSettings(max_bytes=100)).get(
        "https://a.example.com/"
    )
    assert result.body == b"x" * 100


def test_the_cap_applies_while_streaming_not_after_reading_everything() -> None:
    pulled = 0

    class Endless(httpx.SyncByteStream):
        def __iter__(self):  # type: ignore[no-untyped-def]
            nonlocal pulled
            while True:
                pulled += 1
                yield b"x" * 100

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Endless())

    result = make_client(handler, settings=HttpSettings(max_bytes=250)).get(
        "https://a.example.com/"
    )
    assert result.error == "response too large"
    assert pulled == 3


def test_timeout_becomes_an_error_result_without_the_url() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    result = make_client(handler).get("https://a.example.com/x?token=secret")
    assert (result.status, result.body, result.error) == (None, None, "timeout")


def test_connection_error_becomes_an_error_result_without_the_url() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    result = make_client(handler).get("https://a.example.com/x?token=secret")
    assert result.status is None
    assert result.error == "network error (ConnectError)"
    assert "secret" not in str(result.error)


def test_redirects_are_followed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old":
            return httpx.Response(302, headers={"Location": "https://a.example.com/new"})
        return httpx.Response(200, content=b"moved")

    result = make_client(handler).get("https://a.example.com/old")
    assert (result.status, result.body) == (200, b"moved")


def test_a_redirect_loop_gives_an_error_without_the_url() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://a.example.com/loop?token=secret"})

    result = make_client(handler).get("https://a.example.com/loop?token=secret")
    assert result.status is None
    assert result.error == "too many redirects"


def test_failures_do_not_log_query_strings(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with caplog.at_level(logging.DEBUG):
        make_client(handler).get("https://a.example.com/jobs?token=secret")
    assert "a.example.com/jobs" in caplog.text
    assert "secret" not in caplog.text


def test_creating_a_client_keeps_httpx_and_httpcore_logging_below_info() -> None:
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.NOTSET)
    make_client(ok)
    for name in ("httpx", "httpcore"):
        assert logging.getLogger(name).getEffectiveLevel() >= logging.WARNING


def test_a_stricter_log_level_is_left_alone() -> None:
    logging.getLogger("httpx").setLevel(logging.ERROR)
    make_client(ok)
    assert logging.getLogger("httpx").level == logging.ERROR


def test_a_slow_trickle_is_cut_off_at_the_total_deadline() -> None:
    clock = FakeClock()

    class Trickle(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            while True:
                clock.advance(8)  # each read is quick, but they never end
                yield b"x"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Trickle())

    result = make_client(handler, clock, HttpSettings(timeout_s=20)).get("https://a.example.com/")
    assert (result.status, result.body, result.error) == (None, None, "timed out")


def test_close_and_context_manager_release_the_client() -> None:
    with make_client(ok) as client:
        client.get("https://a.example.com/")
    with pytest.raises(RuntimeError):
        client.get("https://a.example.com/")


def too_many(retry_after: str | None) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        headers = {} if retry_after is None else {"Retry-After": retry_after}
        return httpx.Response(429, headers=headers)

    return handler


def test_a_429_without_retry_after_keeps_the_host_quiet_for_a_minute() -> None:
    clock = FakeClock()
    client = make_client(too_many(None), clock)
    client.get("https://a.example.com/one")
    client.get("https://a.example.com/two")
    assert clock.sleeps == [pytest.approx(60)]


def test_a_longer_retry_after_wins_over_the_minimum() -> None:
    clock = FakeClock()
    client = make_client(too_many("300"), clock)
    client.get("https://a.example.com/one")
    client.get("https://a.example.com/two")
    assert clock.sleeps == [pytest.approx(300)]


def test_a_shorter_retry_after_still_waits_a_minute() -> None:
    clock = FakeClock()
    client = make_client(too_many("5"), clock)
    client.get("https://a.example.com/one")
    client.get("https://a.example.com/two")
    assert clock.sleeps == [pytest.approx(60)]


@pytest.mark.parametrize("value", ["Wed, 21 Oct 2026 07:28:00 GMT", "soon", "-5", "1.5", ""])
def test_a_retry_after_that_is_not_a_number_of_seconds_is_ignored(value: str) -> None:
    clock = FakeClock()
    client = make_client(too_many(value), clock)
    client.get("https://a.example.com/one")
    client.get("https://a.example.com/two")
    assert clock.sleeps == [pytest.approx(60)]


def test_a_429_does_not_delay_other_hosts() -> None:
    clock = FakeClock()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429 if request.url.host == "a.example.com" else 200, content=b"{}")

    client = make_client(handler, clock)
    client.get("https://a.example.com/")
    client.get("https://b.example.com/")
    assert clock.sleeps == []


def test_the_host_is_free_again_once_the_backoff_has_passed() -> None:
    clock = FakeClock()
    client = make_client(too_many(None), clock)
    client.get("https://a.example.com/one")
    clock.advance(61)
    client.get("https://a.example.com/two")
    assert clock.sleeps == []


def test_a_403_does_not_back_off_the_host() -> None:
    clock = FakeClock()
    client = make_client(lambda request: httpx.Response(403), clock)
    client.get("https://a.example.com/one")
    client.get("https://a.example.com/two")
    assert clock.sleeps == [pytest.approx(1.0)]


def test_a_huge_retry_after_is_capped_at_five_minutes() -> None:
    clock = FakeClock()
    client = make_client(too_many("3600"), clock)
    client.get("https://a.example.com/one")
    client.get("https://a.example.com/two")
    assert clock.sleeps == [pytest.approx(300)]


def test_spaces_around_retry_after_are_trimmed() -> None:
    clock = FakeClock()
    client = make_client(too_many(" 120 "), clock)
    client.get("https://a.example.com/one")
    client.get("https://a.example.com/two")
    assert clock.sleeps == [pytest.approx(120)]
