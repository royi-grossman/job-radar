import httpx

from job_radar.db.api import AtsBoard
from job_radar.poller.api import PoliteClient, fetch_board
from job_radar.poller.endpoints import company_data, jobs_url, lookup_board_name, slug_words
from tests.poller.unit.helpers import make_client


def board(
    ats: str, token: str, extra: dict[str, str] | None = None, etag: str | None = None
) -> AtsBoard:
    return AtsBoard(
        id=1, company_id=1, ats=ats, token=token, extra=extra or {}, found_by="t", etag=etag
    )


COMEET_PAGE = b"""<html><script>
window.COMPANY_DATA = {"name": "Acme {Labs}", "company_uid": "99.AAA", "token": "tok123",
 "nested": {"a": [1, 2]}};
window.other = {};
</script></html>"""


def test_jobs_urls_for_each_hiring_system() -> None:
    assert jobs_url(board("greenhouse", "acme")) == (
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"
    )
    assert (
        jobs_url(board("lever", "acme-labs"))
        == "https://api.lever.co/v0/postings/acme-labs?mode=json"
    )
    comeet = board("comeet", "acme/12.345", {"slug": "acme", "uid": "12.345", "api_token": "tk"})
    assert jobs_url(comeet) == (
        "https://www.comeet.com/careers-api/2.0/company/12.345/positions?token=tk&details=true"
    )


def test_comeet_board_without_a_token_has_no_jobs_url_and_makes_no_request() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200)

    comeet = board("comeet", "acme/12.345", {"slug": "acme", "uid": "12.345"})
    assert jobs_url(comeet) is None
    result = fetch_board(make_client(handler), comeet)
    assert (result.status, result.body) == (None, None)
    assert result.error
    assert calls == []


def test_unsafe_token_characters_are_escaped_in_the_path() -> None:
    assert "/boards/a%2Fb%3Fc/" in (jobs_url(board("greenhouse", "a/b?c")) or "")


def test_only_greenhouse_boards_send_their_stored_etag() -> None:
    seen: dict[str, str | None] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[request.url.host] = request.headers.get("if-none-match")
        return httpx.Response(200, content=b"[]")

    client = make_client(handler)
    fetch_board(client, board("greenhouse", "acme", etag='"g"'))
    fetch_board(client, board("lever", "acme", etag='"l"'))
    assert seen == {"boards-api.greenhouse.io": '"g"', "api.lever.co": None}


def test_company_data_is_read_even_with_braces_inside_strings() -> None:
    data = company_data(COMEET_PAGE)
    assert data is not None
    assert (data["name"], data["token"], data["company_uid"]) == ("Acme {Labs}", "tok123", "99.AAA")


def test_company_data_missing_or_broken_gives_none() -> None:
    assert company_data(b"<html>nothing here</html>") is None
    assert company_data(b"COMPANY_DATA = {'name': 'x'};") is None
    assert company_data(b"COMPANY_DATA = [1, 2];") is None


def test_slug_words_turns_separators_into_spaces() -> None:
    assert slug_words("acme-labs_il.co") == "acme labs il co"


def page_client(body: bytes, status: int = 200) -> tuple[PoliteClient, list[str]]:
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        return httpx.Response(status, content=body)

    return make_client(handler), urls


def test_greenhouse_name_comes_from_the_board_endpoint() -> None:
    client, urls = page_client(b'{"name": "Acme Labs"}')
    found = lookup_board_name(client, board("greenhouse", "acme"))
    assert found.name == "Acme Labs"
    assert urls == ["https://boards-api.greenhouse.io/v1/boards/acme"]


def test_greenhouse_failures_have_no_name() -> None:
    for status, body in ((404, b"{}"), (200, b"<html>"), (200, b'{"name": " "}'), (200, b"[]")):
        client, _ = page_client(body, status)
        found = lookup_board_name(client, board("greenhouse", "acme"))
        assert found.name is None
        assert found.failure
        assert not found.blocked


def test_a_refusal_is_reported_as_blocked() -> None:
    for status in (403, 429):
        client, _ = page_client(b"", status)
        found = lookup_board_name(client, board("greenhouse", "acme"))
        assert found.blocked
        assert found.name is None


def test_comeet_name_token_and_changed_uid_come_from_the_page() -> None:
    client, urls = page_client(COMEET_PAGE)
    found = lookup_board_name(
        client, board("comeet", "acme/12.345", {"slug": "acme", "uid": "12.345"})
    )
    assert found.name == "Acme {Labs}"
    assert dict(found.extra) == {"api_token": "tok123", "api_uid": "99.AAA"}
    assert urls == ["https://www.comeet.com/jobs/acme/12.345"]


def test_comeet_same_uid_is_not_repeated_in_extra() -> None:
    client, _ = page_client(COMEET_PAGE)
    found = lookup_board_name(
        client, board("comeet", "acme/99.AAA", {"slug": "acme", "uid": "99.AAA"})
    )
    assert dict(found.extra) == {"api_token": "tok123"}


def test_comeet_page_with_missing_keys_or_data_has_no_name() -> None:
    pages = (
        b"<html></html>",
        b'COMPANY_DATA = {"name": "Acme"};',
        b'COMPANY_DATA = {"token": "t"};',
    )
    for page in pages:
        client, _ = page_client(page)
        found = lookup_board_name(client, board("comeet", "a/1", {"slug": "a", "uid": "1"}))
        assert found.name is None
        assert found.failure


def test_lever_name_is_the_slug_once_the_board_answers() -> None:
    client, urls = page_client(b"[]")
    found = lookup_board_name(client, board("lever", "acme-labs"))
    assert found.name == "acme labs"
    assert urls == ["https://api.lever.co/v0/postings/acme-labs?mode=json&limit=1"]


def test_lever_board_that_is_gone_has_no_name() -> None:
    client, _ = page_client(b"", status=404)
    found = lookup_board_name(client, board("lever", "acme-labs"))
    assert found.name is None
    assert found.failure == "HTTP 404"
    assert not found.blocked


def test_jobs_url_prefers_the_uid_found_on_the_page_over_the_synced_one() -> None:
    extra = {"slug": "acme", "uid": "1.2", "api_uid": "9.A", "api_token": "tk"}
    assert "/company/9.A/positions?" in (jobs_url(board("comeet", "acme/1.2", extra)) or "")


def test_company_data_skips_a_nameless_or_broken_first_block() -> None:
    page = (
        b'COMPANY_DATA = {"token": "t"}; COMPANY_DATA = {broken; '
        b'COMPANY_DATA = {"name": "Acme", "token": "t2"};'
    )
    data = company_data(page)
    assert data is not None
    assert data["token"] == "t2"
