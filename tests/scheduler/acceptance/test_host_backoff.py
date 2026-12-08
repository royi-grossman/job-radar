"""A 429 slows the whole host; other answers and other hosts are not affected."""

import httpx
import pytest

from tests.poller.acceptance.support import FakeTime, make_client

A = "https://one.example.test/jobs"
A_OTHER_PATH = "https://one.example.test/other"
B = "https://two.example.test/jobs"


def throttled_then_ok(status: int, headers: dict[str, str] | None = None) -> httpx.MockTransport:
    """The first request to a host gets ``status``; every later one gets 200."""
    seen: set[str] = set()

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host in seen:
            return httpx.Response(200, content=b"ok")
        seen.add(host)
        return httpx.Response(status, content=b"slow down", headers=headers or {})

    return httpx.MockTransport(handler)


def test_429_without_retry_after_waits_a_minute_before_the_next_request() -> None:
    clock = FakeTime()
    with make_client(throttled_then_ok(429), clock) as client:
        assert client.get(A).status == 429
        assert client.get(A).status == 200
    assert clock.sleeps == [pytest.approx(60.0, abs=1.5)]


def test_retry_after_longer_than_a_minute_is_used() -> None:
    clock = FakeTime()
    with make_client(throttled_then_ok(429, {"Retry-After": "120"}), clock) as client:
        client.get(A)
        client.get(A)
    assert clock.sleeps == [pytest.approx(120.0, abs=1.5)]


def test_retry_after_shorter_than_a_minute_is_raised_to_a_minute() -> None:
    clock = FakeTime()
    with make_client(throttled_then_ok(429, {"Retry-After": "10"}), clock) as client:
        client.get(A)
        client.get(A)
    assert clock.sleeps == [pytest.approx(60.0, abs=1.5)]


def test_retry_after_zero_still_waits_a_minute() -> None:
    clock = FakeTime()
    with make_client(throttled_then_ok(429, {"Retry-After": "0"}), clock) as client:
        client.get(A)
        client.get(A)
    assert clock.sleeps == [pytest.approx(60.0, abs=1.5)]


@pytest.mark.parametrize("value", ["Wed, 21 Oct 2026 07:28:00 GMT", "soon", "", "-30", "1e3x"])
def test_retry_after_that_is_not_a_number_of_seconds_is_ignored(value: str) -> None:
    clock = FakeTime()
    with make_client(throttled_then_ok(429, {"Retry-After": value}), clock) as client:
        client.get(A)
        client.get(A)
    assert clock.sleeps == [pytest.approx(60.0, abs=1.5)]


def test_the_wait_counts_from_the_moment_of_the_429() -> None:
    clock = FakeTime()
    with make_client(throttled_then_ok(429), clock) as client:
        client.get(A)
        clock.advance(45)
        client.get(A)
    assert clock.sleeps == [pytest.approx(15.0, abs=1.5)]


def test_no_wait_once_the_backoff_has_passed() -> None:
    clock = FakeTime()
    with make_client(throttled_then_ok(429), clock) as client:
        client.get(A)
        clock.advance(61)
        client.get(A)
    assert clock.sleeps == []


def test_the_backoff_covers_every_path_of_the_host() -> None:
    clock = FakeTime()
    with make_client(throttled_then_ok(429), clock) as client:
        client.get(A)
        client.get(A_OTHER_PATH)
    assert clock.sleeps == [pytest.approx(60.0, abs=1.5)]


def test_another_host_is_not_delayed() -> None:
    clock = FakeTime()
    with make_client(throttled_then_ok(429), clock) as client:
        client.get(A)
        assert client.get(B).status == 429
    assert clock.sleeps == []


def test_a_429_from_one_host_does_not_delay_a_later_request_to_another_host() -> None:
    clock = FakeTime()
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if request.url.host == "one.example.test" and seen.count("one.example.test") == 1:
            return httpx.Response(429, headers={"Retry-After": "300"})
        return httpx.Response(200, content=b"ok")

    with make_client(httpx.MockTransport(handler), clock) as client:
        client.get(A)
        client.get(B)
        client.get(B)
    assert clock.sleeps == [pytest.approx(1.0, abs=0.01)]


def test_403_does_not_slow_the_host_beyond_the_normal_pause() -> None:
    clock = FakeTime()
    with make_client(throttled_then_ok(403), clock) as client:
        assert client.get(A).status == 403
        assert client.get(A).status == 200
    assert clock.sleeps == [pytest.approx(1.0, abs=0.01)]


@pytest.mark.parametrize("status", [200, 404, 500, 503])
def test_other_answers_do_not_back_the_host_off(status: int) -> None:
    clock = FakeTime()
    with make_client(throttled_then_ok(status, {"Retry-After": "300"}), clock) as client:
        client.get(A)
        client.get(A)
    assert clock.sleeps == [pytest.approx(1.0, abs=0.01)]


def test_a_second_429_backs_off_again() -> None:
    clock = FakeTime()
    transport = httpx.MockTransport(lambda request: httpx.Response(429))
    with make_client(transport, clock) as client:
        client.get(A)
        client.get(A)
        client.get(A)
    assert len(clock.sleeps) == 2
    assert all(s == pytest.approx(60.0, abs=1.5) for s in clock.sleeps)


def test_the_429_answer_is_a_result_not_an_exception() -> None:
    clock = FakeTime()
    with make_client(throttled_then_ok(429, {"Retry-After": "5"}), clock) as client:
        result = client.get(A)
    assert result.status == 429
    assert result.error is None
