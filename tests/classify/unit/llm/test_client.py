"""The chat completions client, against a mock transport (no network)."""

import json
from collections.abc import Callable

import httpx
import pytest

from job_radar.classify.llm import client as client_module
from job_radar.classify.llm.api import ChatClient, LlmFailed, LlmUnavailable
from job_radar.settings import LlmSettings, SettingsError

KEY = "sk-test-secret-123"
MESSAGES = [{"role": "user", "content": "hi"}]


def reply(text: str = "{}") -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


def make(handler: Callable[[httpx.Request], httpx.Response], key: str | None = KEY) -> ChatClient:
    settings = LlmSettings("https://llm.example/v1", "m-1", key)
    return ChatClient(settings, httpx.MockTransport(handler))


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waited: list[float] = []
    monkeypatch.setattr("time.sleep", waited.append)
    return waited


def test_the_request_goes_to_the_chat_endpoint_with_the_key_in_the_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return reply("hello")

    assert make(handler).complete(MESSAGES) == "hello"
    (request,) = seen
    assert str(request.url) == "https://llm.example/v1/chat/completions"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    body = json.loads(request.content)
    assert body["model"] == "m-1"
    assert body["messages"] == MESSAGES
    assert KEY not in request.content.decode()


def test_no_key_means_no_authorization_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return reply()

    make(handler, key=None).complete(MESSAGES)
    assert "Authorization" not in seen[0].headers


def test_rate_limits_are_retried_and_retry_after_is_respected(sleeps: list[float]) -> None:
    answers = iter([httpx.Response(429, headers={"Retry-After": "7"}), reply("ok")])
    assert make(lambda _: next(answers)).complete(MESSAGES) == "ok"
    assert sleeps == [7.0]


def test_a_long_retry_after_is_capped(sleeps: list[float]) -> None:
    answers = iter([httpx.Response(503, headers={"Retry-After": "86400"}), reply("ok")])
    make(lambda _: next(answers)).complete(MESSAGES)
    assert sleeps == [client_module.MAX_WAIT_SECONDS]


def test_there_are_at_most_three_tries(sleeps: list[float]) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(500, text="boom " + KEY)

    with pytest.raises(LlmFailed) as caught:
        make(handler).complete(MESSAGES)
    assert len(calls) == 3
    assert len(sleeps) == 2
    assert KEY not in str(caught.value)
    assert "boom" not in str(caught.value)


def test_a_timeout_is_retried(sleeps: list[float]) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return reply("late")

    assert make(handler).complete(MESSAGES) == "late"


@pytest.mark.parametrize("status", [401, 403])
def test_refused_access_stops_at_once(status: int, sleeps: list[float]) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(status, text=KEY)

    with pytest.raises(LlmUnavailable) as caught:
        make(handler).complete(MESSAGES)
    assert len(calls) == 1
    assert KEY not in str(caught.value)


def test_a_redirect_is_not_followed() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(302, headers={"Location": "https://evil.example/"})

    with pytest.raises(LlmUnavailable):
        make(handler).complete(MESSAGES)
    assert [r.url.host for r in calls] == ["llm.example"]


def test_another_client_error_fails_only_this_request(sleeps: list[float]) -> None:
    with pytest.raises(LlmFailed):
        make(lambda _: httpx.Response(400)).complete(MESSAGES)
    assert sleeps == []


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": None}}]}),
    ],
)
def test_an_unreadable_reply_fails_the_request(response: httpx.Response) -> None:
    with pytest.raises(LlmFailed):
        make(lambda _: response).complete(MESSAGES)


def test_the_key_is_not_in_any_repr() -> None:
    settings = LlmSettings("https://llm.example/v1", "m-1", KEY)
    assert KEY not in repr(settings)
    assert KEY not in repr(ChatClient(settings))


@pytest.mark.parametrize(
    "url",
    [
        "http://llm.example/v1",
        "ftp://llm.example",
        "llm.example/v1",
        "https://user:pw@llm.example/",
    ],
)
def test_only_https_is_accepted_for_remote_hosts(url: str) -> None:
    with pytest.raises(SettingsError):
        LlmSettings(url, "m")


@pytest.mark.parametrize(
    "url", ["http://localhost:11434/v1", "http://127.0.0.1:8080/v1", "http://[::1]:8080/v1"]
)
def test_plain_http_is_allowed_for_loopback(url: str) -> None:
    assert LlmSettings(url, "m").base_url == url


def test_the_settings_come_from_the_environment() -> None:
    env = {
        "RADAR_LLM_BASE_URL": "https://x.example/v1",
        "RADAR_LLM_MODEL": "m",
        "RADAR_LLM_API_KEY": KEY,
    }
    settings = LlmSettings.from_env(env)
    assert (settings.base_url, settings.model, settings.api_key) == (
        "https://x.example/v1",
        "m",
        KEY,
    )
    assert LlmSettings.from_env({**env, "RADAR_LLM_API_KEY": ""}).api_key is None


def test_missing_settings_are_named() -> None:
    with pytest.raises(SettingsError, match="RADAR_LLM_BASE_URL, RADAR_LLM_MODEL"):
        LlmSettings.from_env({})


@pytest.mark.parametrize(
    ("url", "key"),
    [
        ("https://llm.example/v1?key=abc", None),
        ("https://llm.example/v1#part", None),
        ("https://llm.example/v1", "cl\u00e9"),
        ("https://llm.example/v1", "two\nlines"),
    ],
)
def test_settings_refuse_what_could_leak_or_break_the_request(url: str, key: str | None) -> None:
    with pytest.raises(SettingsError) as caught:
        LlmSettings(url, "m", key)
    assert "abc" not in str(caught.value)
    assert key is None or key not in str(caught.value)
