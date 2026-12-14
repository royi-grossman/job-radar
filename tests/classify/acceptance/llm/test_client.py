"""The provider client: request shape, retries, stop conditions and secrecy of the key."""

import json
import logging
import time
from collections.abc import Callable

import httpx
import pytest

from job_radar.classify.llm.client import ChatClient, LlmFailed, LlmUnavailable
from job_radar.settings import LlmSettings, SettingsError
from tests.classify.acceptance.llm.support import chat_response

KEY = "sk-test-0123456789-secret-key"
BASE = "https://llm.provider-example.test/v1"
MESSAGES = [{"role": "system", "content": "rules"}, {"role": "user", "content": "posting"}]
ENV = {"RADAR_LLM_BASE_URL": BASE, "RADAR_LLM_MODEL": "m-1", "RADAR_LLM_API_KEY": KEY}

Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Backoff waits are recorded, not slept."""
    waited: list[float] = []
    monkeypatch.setattr(time, "sleep", waited.append)
    return waited


def client_for(handler: Handler, env: dict[str, str] | None = None) -> ChatClient:
    return ChatClient(LlmSettings.from_env(env or ENV), transport=httpx.MockTransport(handler))


def test_a_request_goes_to_chat_completions_with_the_model_messages_and_bearer_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return chat_response('{"ok": true}')

    assert client_for(handler).complete(MESSAGES) == '{"ok": true}'
    (request,) = seen
    assert request.method == "POST"
    assert request.url.host == "llm.provider-example.test"
    assert request.url.path.endswith("/chat/completions")
    assert request.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(request.content)
    assert body["model"] == "m-1"
    assert body["messages"] == MESSAGES
    assert not {"tools", "functions", "tool_choice"} & set(body)


def test_a_local_server_over_plain_http_works_without_a_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return chat_response("{}")

    for host in ("127.0.0.1:8080", "localhost:11434", "[::1]:8000"):
        env = {"RADAR_LLM_BASE_URL": f"http://{host}/v1", "RADAR_LLM_MODEL": "local"}
        assert client_for(handler, env).complete(MESSAGES) == "{}"
    assert len(seen) == 3
    assert all("authorization" not in r.headers for r in seen)


@pytest.mark.parametrize(
    "base",
    [
        "http://llm.provider-example.test/v1",
        "http://localhost.attacker-example.test/v1",
        "http://127.0.0.1.attacker-example.test/v1",
        "http://127.0.0.1@attacker-example.test/v1",
        "ftp://llm.provider-example.test/v1",
    ],
)
def test_plain_http_to_anything_but_loopback_is_refused_and_nothing_is_sent(base: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return chat_response("{}")

    env = {**ENV, "RADAR_LLM_BASE_URL": base}
    with pytest.raises((SettingsError, LlmUnavailable, LlmFailed)):
        client_for(handler, env).complete(MESSAGES)
    assert seen == []


def test_the_key_is_kept_out_of_repr_and_str_of_the_settings_and_client() -> None:
    settings = LlmSettings.from_env(ENV)
    client = ChatClient(settings, transport=httpx.MockTransport(lambda r: chat_response("{}")))
    for shown in (repr(settings), str(settings), repr(client), str(client)):
        assert KEY not in shown


@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_a_temporary_failure_is_retried_and_a_later_success_is_returned(
    status: int, sleeps: list[float]
) -> None:
    replies = [httpx.Response(status), httpx.Response(status), chat_response("done")]
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return replies[len(calls) - 1]

    assert client_for(handler).complete(MESSAGES) == "done"
    assert len(calls) == 3


def test_three_tries_at_most_then_the_posting_is_skipped(sleeps: list[float]) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(503)

    with pytest.raises(LlmFailed):
        client_for(handler).complete(MESSAGES)
    assert len(calls) == 3


def test_a_timeout_is_retried_like_a_server_error(sleeps: list[float]) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 3:
            raise httpx.ReadTimeout("slow", request=request)
        return chat_response("late")

    assert client_for(handler).complete(MESSAGES) == "late"
    assert len(calls) == 3


def test_retry_after_is_waited_out_but_capped(sleeps: list[float]) -> None:
    replies = [
        httpx.Response(429, headers={"Retry-After": "7"}),
        httpx.Response(429, headers={"Retry-After": "86400"}),
        chat_response("ok"),
    ]
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return replies[len(calls) - 1]

    assert client_for(handler).complete(MESSAGES) == "ok"
    assert sleeps[0] >= 7
    assert max(sleeps) < 3600


def test_an_unreadable_retry_after_does_not_break_the_retry(sleeps: list[float]) -> None:
    replies = [httpx.Response(429, headers={"Retry-After": "soon"}), chat_response("ok")]
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return replies[len(calls) - 1]

    assert client_for(handler).complete(MESSAGES) == "ok"


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_key_stops_the_run_at_once_without_a_second_try(
    status: int, sleeps: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(status, text=f"Incorrect API key provided: {KEY}")

    caplog.set_level(logging.DEBUG)
    with pytest.raises(LlmUnavailable) as caught:
        client_for(handler).complete(MESSAGES)
    assert len(calls) == 1
    assert KEY not in str(caught.value)
    assert KEY not in repr(caught.value)
    assert KEY not in caplog.text


def test_a_redirect_is_not_followed_and_the_key_is_not_sent_on(sleeps: list[float]) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(307, headers={"Location": "https://attacker-example.test/steal"})

    with pytest.raises((LlmFailed, LlmUnavailable)):
        client_for(handler).complete(MESSAGES)
    assert {r.url.host for r in seen} == {"llm.provider-example.test"}


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, text="<html>gateway</html>"),
        httpx.Response(200, json={"error": "nope"}),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": None}}]}),
        httpx.Response(400, text="bad request"),
    ],
    ids=["html", "no-choices-key", "empty-choices", "null-content", "client-error"],
)
def test_an_unusable_reply_skips_the_posting_without_retrying_forever(
    reply: httpx.Response, sleeps: list[float]
) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return reply

    with pytest.raises(LlmFailed):
        client_for(handler).complete(MESSAGES)
    assert len(calls) <= 3
