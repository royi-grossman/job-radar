"""The companies summary, one company's page and the logo."""

from datetime import timedelta

import pytest

from tests.api.support import Api, add_logo, now

pytestmark = pytest.mark.integration


def test_list_rows_have_size_category_and_logo_and_filter_by_them(api: Api) -> None:
    add_logo(api.techmap, "111")
    a = api.seed.company("A", size="s", category="Cyber", number="111")
    api.seed.company("B", size="m", category="Fintech", number="222")
    api.seed.company("C", size="l", category="Cyber")
    rows = {r["name"]: r for r in api.get("/companies")["items"]}
    assert (rows["A"]["size"], rows["A"]["category"], rows["A"]["has_logo"]) == ("s", "Cyber", True)
    assert rows["B"]["has_logo"] is False
    assert rows["C"]["has_logo"] is False
    assert a

    def names(**params: str | list[str]) -> list[str]:
        return [r["name"] for r in api.get("/companies", **params)["items"]]

    assert names(size="s") == ["A"]
    assert names(size=["s", "m"]) == ["A", "B"]
    assert names(category="Cyber") == ["A", "C"]
    assert names(category="Cyber", size="l") == ["C"]
    assert names(size="xl") == []


def test_summary_counts_cover_every_company_once(api: Api) -> None:
    with_board = api.seed.company("Board", size="s", category="Cyber")
    api.seed.board(with_board)
    pending = api.seed.company("Pending", careers_url="https://pending.test/jobs")
    api.seed.board(pending, status="pending_review")
    api.seed.company("Careers", size="m", careers_url="https://careers.test")
    api.seed.company("Blank", size="m", careers_url="   ")
    api.seed.company("Nothing", category="Cyber")
    api.seed.company_change(with_board, at=now() - timedelta(days=2))
    api.seed.company_change(with_board, field="name", at=now() - timedelta(days=1))
    api.seed.company_change(api.seed.company("Old"), at=now() - timedelta(days=30))
    body = api.get("/companies/summary")
    assert body["total"] == 6
    assert body["coverage"] == {"board": 1, "careers_only": 2, "none": 3}
    assert body["sizes"] == [{"value": "m", "count": 2}, {"value": "s", "count": 1}]
    assert body["categories"] == [{"value": "Cyber", "count": 2}]
    assert body["changed_last_7_days"] == 1


def test_summary_of_an_empty_database(api: Api) -> None:
    assert api.get("/companies/summary") == {
        "total": 0,
        "coverage": {"board": 0, "careers_only": 0, "none": 0},
        "sizes": [],
        "categories": [],
        "changed_last_7_days": 0,
    }


def test_the_company_page(api: Api) -> None:
    add_logo(api.techmap, "555")
    company = api.seed.company(
        "Acme",
        name_he="אקמה",
        legal_name_he="אקמה בעמ",
        domain="acme.test",
        size="m",
        category="Cyber",
        number="555",
        careers_url="https://acme.test/careers",
    )
    board = api.seed.board(
        company,
        "comeet",
        token="acme/ABC.123",
        extra={"api_token": "SECRET-TOKEN", "slug": "acme", "uid": "ABC.123"},
        match_score=91.5,
    )
    api.seed.source_run(
        board,
        now() - timedelta(hours=2),
        "failed",
        error="HTTP 500 for https://x.test/p?token=SECRET-TOKEN&details=true",
    )
    api.seed.watch_company(api.user_id, company)
    api.seed.posting(company, board_id=board)
    api.seed.posting(company, board_id=board, closed=True)
    for i in range(60):
        api.seed.company_change(company, "size", f"o{i}", f"n{i}", at=now() - timedelta(minutes=i))
    body = api.get(f"/companies/{company}")
    assert body["name"] == "Acme"
    assert body["name_he"] == "אקמה"
    assert body["legal_name_he"] == "אקמה בעמ"
    assert body["company_number"] == "555"
    assert body["careers_url"] == "https://acme.test/careers"
    assert (body["size"], body["category"]) == ("m", "Cyber")
    assert body["watched"] is True
    assert body["has_logo"] is True
    assert body["open_israel_postings"] == 1
    [shown] = body["boards"]
    assert shown["token"] == "acme/ABC.123"
    assert shown["status"] == "ok"
    assert shown["match_score"] == 91.5
    assert shown["found_by"] == "test"
    assert shown["tier"] == "normal"
    assert "SECRET-TOKEN" not in shown["last_error"]
    assert shown["last_error"].startswith("HTTP 500")
    assert len(body["changes"]) == 50
    assert body["changes"][0] == {
        "field": "size",
        "old_value": "o0",
        "new_value": "n0",
        "source": "techmap",
        "at": body["changes"][0]["at"],
    }
    assert [c["old_value"] for c in body["changes"][:3]] == ["o0", "o1", "o2"]


def test_the_company_page_never_holds_private_board_details(api: Api) -> None:
    company = api.seed.company("Acme")
    api.seed.board(company, "comeet", extra={"api_token": "SECRET-TOKEN"})
    text = api.client.get(f"/api/v1/companies/{company}").text
    assert "SECRET-TOKEN" not in text
    assert "api_token" not in text
    assert "extra" not in text


def test_a_board_whose_latest_run_succeeded_has_no_error(api: Api) -> None:
    company = api.seed.company("Acme")
    board = api.seed.board(company)
    api.seed.source_run(board, now() - timedelta(hours=3), "failed", error="HTTP 500")
    api.seed.source_run(board, now() - timedelta(hours=1), "ok")
    [shown] = api.get(f"/companies/{company}")["boards"]
    assert shown["last_error"] is None


def test_a_company_without_boards_or_changes(api: Api) -> None:
    company = api.seed.company("Bare")
    body = api.get(f"/companies/{company}")
    assert body["boards"] == []
    assert body["changes"] == []
    assert body["has_logo"] is False
    assert body["watched"] is False
    assert body["open_israel_postings"] == 0


def test_an_unknown_company_is_404(api: Api) -> None:
    assert api.client.get("/api/v1/companies/999999").status_code == 404
    assert api.client.get("/api/v1/companies/999999/logo").status_code == 404


def test_the_logo_is_served_with_a_day_of_cache(api: Api) -> None:
    add_logo(api.techmap, "7", name="a-logo.webp", data=b"WEBP-BYTES")
    company = api.seed.company("Acme", number="7")
    response = api.client.get(f"/api/v1/companies/{company}/logo")
    assert response.status_code == 200
    assert response.content == b"WEBP-BYTES"
    assert response.headers["content-type"] == "image/webp"
    assert "max-age=86400" in response.headers["cache-control"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_a_company_without_a_logo_file_is_404(api: Api) -> None:
    add_logo(api.techmap, "8")
    company = api.seed.company("NoLogo", number="9")
    nameless = api.seed.company("Nameless")
    assert api.client.get(f"/api/v1/companies/{company}/logo").status_code == 404
    assert api.client.get(f"/api/v1/companies/{nameless}/logo").status_code == 404


@pytest.mark.parametrize(
    "pointer",
    [
        "logos/../secret.txt",
        "../secret.txt",
        "/etc/passwd",
        "logos/..\\secret.txt",
        "logos/missing.webp",
        "logos/sub/inner.webp",
        "secret.txt",
        "",
    ],
)
def test_a_logo_path_cannot_leave_the_logos_folder(api: Api, pointer: str) -> None:
    add_logo(api.techmap, "10", logo_file=pointer)
    (api.techmap / "secret.txt").write_text("private", encoding="utf-8")
    company = api.seed.company("Evil", number="10")
    assert api.client.get(f"/api/v1/companies/{company}/logo").status_code == 404
    assert api.get(f"/companies/{company}")["has_logo"] is False


def test_a_logo_file_that_is_not_an_image_type_is_not_served(api: Api) -> None:
    add_logo(api.techmap, "11", name="notes.txt")
    company = api.seed.company("Texty", number="11")
    assert api.client.get(f"/api/v1/companies/{company}/logo").status_code == 404


def test_a_broken_company_file_is_skipped(api: Api) -> None:
    add_logo(api.techmap, "12")
    (api.techmap / "companies" / "13.json").write_text("{not json", encoding="utf-8")
    good = api.seed.company("Good", number="12")
    bad = api.seed.company("Bad", number="13")
    assert api.get(f"/companies/{good}")["has_logo"] is True
    assert api.get(f"/companies/{bad}")["has_logo"] is False


def test_the_logo_index_is_read_once_per_process(api: Api) -> None:
    add_logo(api.techmap, "20")
    first = api.seed.company("First", number="20")
    assert api.get(f"/companies/{first}")["has_logo"] is True
    add_logo(api.techmap, "21")
    second = api.seed.company("Second", number="21")
    assert api.get(f"/companies/{second}")["has_logo"] is False
