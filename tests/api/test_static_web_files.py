"""Serving the built web app. No database: the lifespan is not run."""

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from job_radar.api.app import create_app
from job_radar.settings import ApiSettings

URL = "postgresql+psycopg://u:p@127.0.0.1:1/db"
INDEX = "<!doctype html><title>app</title>"


def _client(web_dist: Path | None) -> TestClient:
    app = create_app(ApiSettings(db_url=URL, web_dist=web_dist))
    return TestClient(app, base_url="http://localhost")


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text(INDEX)
    (folder / "favicon.svg").write_text("<svg/>")
    (folder / "assets" / "app-abc.js").write_text("export {};")
    (tmp_path / "secret.txt").write_text("secret")
    return folder


@pytest.mark.parametrize("path", ["/", "/jobs?tab=all", "/settings", "/index.html", "/apis"])
def test_page_paths_get_the_uncached_index(dist: Path, path: str) -> None:
    response = _client(dist).get(path)
    assert response.status_code == 200
    assert response.text == INDEX
    assert response.headers["cache-control"] == "no-cache"


def test_build_files_are_cached_forever_and_typed(dist: Path) -> None:
    response = _client(dist).get("/assets/app-abc.js")
    assert response.text == "export {};"
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert response.headers["content-type"].startswith("text/javascript")


def test_other_files_are_served_as_they_are(dist: Path) -> None:
    response = _client(dist).get("/favicon.svg")
    assert response.text == "<svg/>"
    assert "cache-control" not in response.headers


def test_head_is_answered(dist: Path) -> None:
    assert _client(dist).head("/jobs").status_code == 200


def test_a_missing_build_file_is_404(dist: Path) -> None:
    assert _client(dist).get("/assets/gone.js").status_code == 404


@pytest.mark.parametrize("path", ["/api", "/api/v1/nope", "/api/nope"])
def test_unknown_api_paths_stay_json_404(dist: Path, path: str) -> None:
    response = _client(dist).get(path)
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


def test_a_wrong_method_on_an_api_path_stays_405(dist: Path) -> None:
    assert _client(dist).get("/api/v1/labels/1").status_code == 405


@pytest.mark.parametrize(
    "path",
    [
        "/../secret.txt",
        "/%2e%2e/secret.txt",
        "/%2e%2e%2fsecret.txt",
        "/assets/%2e%2e/%2e%2e/secret.txt",
        "/..%5csecret.txt",
        "//etc/passwd",
        "/%00",
        "/" + "a" * 5000,
    ],
)
def test_nothing_outside_the_folder_is_served(dist: Path, path: str) -> None:
    response = _client(dist).get(path)
    assert response.status_code in (200, 404)
    assert "secret" not in response.text
    assert "root:" not in response.text


def test_a_link_leading_out_of_the_folder_is_not_followed(dist: Path) -> None:
    try:
        (dist / "link.txt").symlink_to(dist.parent / "secret.txt")
    except OSError:  # Windows needs a privilege to create one
        pytest.skip("cannot create symlinks here")
    assert _client(dist).get("/link.txt").text == INDEX


def test_a_foreign_host_is_refused_for_pages_too(dist: Path) -> None:
    assert _client(dist).get("/", headers={"Host": "evil.example"}).status_code == 400


def test_the_page_route_is_not_in_the_schema(dist: Path, tmp_path: Path) -> None:
    assert _client(dist).get("/openapi.json").json() == _client(None).get("/openapi.json").json()


@pytest.mark.parametrize("folder", ["absent", "empty", None])
def test_without_an_index_nothing_is_served(tmp_path: Path, folder: str | None) -> None:
    (tmp_path / "empty").mkdir()
    client = _client(None if folder is None else tmp_path / folder)
    assert client.get("/").status_code == 404


def test_startup_says_whether_the_app_is_served(
    dist: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="job_radar.api.web"):
        _client(dist)
        _client(None)
    assert [r.levelname for r in caplog.records] == ["INFO", "INFO"]
