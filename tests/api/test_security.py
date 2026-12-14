"""Host check, CORS, JSON-only writes, route kinds and the health endpoint."""

import dataclasses
import inspect
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import text

from job_radar.api.app import create_app
from tests.api.support import JSON, Api, make_app_settings
from tests.conftest import MigratedDb

pytestmark = pytest.mark.integration

UI_ORIGIN = "http://localhost:5173"


def test_a_foreign_host_header_gets_400(api: Api) -> None:
    assert api.client.get("/api/v1/health", headers={"Host": "evil.example"}).status_code == 400
    assert api.client.get("/api/v1/jobs", headers={"Host": "evil.example:8000"}).status_code == 400


@pytest.mark.parametrize("host", ["localhost", "localhost:8000", "127.0.0.1", "127.0.0.1:8000"])
def test_local_hosts_are_accepted(api: Api, host: str) -> None:
    assert api.client.get("/api/v1/health", headers={"Host": host}).status_code == 200


def test_configured_hosts_are_accepted_and_others_still_refused(migrated_db: MigratedDb) -> None:
    settings = dataclasses.replace(
        make_app_settings(migrated_db), allowed_hosts=("localhost", "radar-api.radar.svc")
    )
    with TestClient(create_app(settings, warm_logos=False), base_url="http://localhost") as client:
        for host in ("radar-api.radar.svc:8000", "localhost"):
            assert client.get("/api/v1/health", headers={"Host": host}).status_code == 200
        assert client.get("/api/v1/health", headers={"Host": "10.1.2.3:8000"}).status_code == 400
        # 127.0.0.1 is only allowed by the default list, which the setting replaces.
        assert client.get("/api/v1/health", headers={"Host": "127.0.0.1"}).status_code == 400


def test_preflight_from_another_origin_is_refused(api: Api) -> None:
    response = api.client.options(
        "/api/v1/labels/1",
        headers={
            "Origin": "http://evil.example",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert "access-control-allow-origin" not in response.headers
    assert response.status_code in (400, 403)


def test_preflight_from_the_ui_origin_is_allowed(api: Api) -> None:
    response = api.client.options(
        "/api/v1/labels/1",
        headers={
            "Origin": UI_ORIGIN,
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == UI_ORIGIN


def test_a_simple_request_from_another_origin_gets_no_cors_header(api: Api) -> None:
    response = api.client.get("/api/v1/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in response.headers
    ok = api.client.get("/api/v1/health", headers={"Origin": "http://127.0.0.1:5173"})
    assert ok.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"


def _watch_count(api: Api) -> int:
    return api.seed.count("SELECT count(*) FROM core.watched_company")


def test_writes_without_json_content_type_get_415(api: Api) -> None:
    company = api.seed.company()
    url = f"/api/v1/companies/{company}/watch"
    attempts = [
        api.client.put(url, content='{"watched": true}', headers={"Content-Type": "text/plain"}),
        api.client.put(url, data={"watched": "true"}),
        api.client.put(url, content='{"watched": true}', headers={"Content-Type": ""}),
        api.client.put(
            url, content="watched=true", headers={"Content-Type": "multipart/form-data"}
        ),
        api.client.post(
            "/api/v1/labels/1/skip", content="{}", headers={"Content-Type": "text/plain"}
        ),
        api.client.patch(url, content="{}", headers={"Content-Type": "text/plain"}),
        api.client.delete(url, headers={"Content-Type": "text/plain"}),
    ]
    assert [r.status_code for r in attempts] == [415] * len(attempts)
    assert _watch_count(api) == 0


def test_json_with_a_charset_is_accepted(api: Api) -> None:
    company = api.seed.company()
    response = api.client.put(
        f"/api/v1/companies/{company}/watch",
        content='{"watched": true}',
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    assert response.status_code == 200
    assert _watch_count(api) == 1
    assert JSON["Content-Type"] == "application/json"


def test_the_media_type_is_compared_case_insensitively(api: Api) -> None:
    company = api.seed.company()
    response = api.client.put(
        f"/api/v1/companies/{company}/watch",
        content='{"watched": true}',
        headers={"Content-Type": "Application/JSON; charset=UTF-8"},
    )
    assert response.status_code == 200


def test_reads_do_not_need_a_content_type(api: Api) -> None:
    assert api.client.get("/api/v1/health").status_code == 200


def _api_routes(app: FastAPI) -> list[APIRoute]:
    """Every endpoint, including those of routers the app includes."""
    found: list[APIRoute] = []
    for route in app.routes:
        children = getattr(getattr(route, "original_router", None), "routes", [route])
        found.extend(r for r in children if isinstance(r, APIRoute))
    return found


def test_every_endpoint_except_the_stream_is_a_plain_def(api: Api) -> None:
    app = cast(FastAPI, api.client.app)
    routes = _api_routes(app)
    assert len(routes) >= 12
    stream = [r for r in routes if r.path == "/api/events"]
    assert len(stream) == 1
    assert inspect.iscoroutinefunction(stream[0].endpoint)
    for route in routes:
        if route.path != "/api/events":
            assert not inspect.iscoroutinefunction(route.endpoint), route.path
            assert not inspect.isasyncgenfunction(route.endpoint), route.path


def test_the_expected_endpoints_exist(api: Api) -> None:
    app = cast(FastAPI, api.client.app)
    found = {(m, r.path) for r in _api_routes(app) for m in (r.methods or set())}
    expected = {
        ("GET", "/api/v1/jobs"),
        ("GET", "/api/v1/jobs/{id}"),
        ("PUT", "/api/v1/jobs/{id}/watch"),
        ("GET", "/api/v1/companies"),
        ("PUT", "/api/v1/companies/{id}/watch"),
        ("GET", "/api/v1/dashboard"),
        ("GET", "/api/v1/labels/next"),
        ("PUT", "/api/v1/labels/{posting_id}"),
        ("POST", "/api/v1/labels/{posting_id}/skip"),
        ("GET", "/api/v1/labels/progress"),
        ("GET", "/api/v1/health"),
        ("GET", "/api/events"),
    }
    assert expected <= found


def test_health_is_ok_while_the_database_is_up(api: Api) -> None:
    response = api.client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_is_503_when_the_database_cannot_be_reached(api: Api) -> None:
    admin = api.db.owner
    name = admin.url.database
    try:
        with admin.begin() as conn:
            conn.execute(text("ALTER ROLE radar_api NOLOGIN"))
            conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE usename = 'radar_api' AND datname = :d"
                ),
                {"d": name},
            )
        response = api.client.get("/api/v1/health")
        assert response.status_code == 503
    finally:
        with admin.begin() as conn:
            conn.execute(text("ALTER ROLE radar_api LOGIN"))
    assert api.client.get("/api/v1/health").status_code == 200
