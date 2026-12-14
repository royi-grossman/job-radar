# ruff: noqa: RUF001
"""The embed run against a real Postgres with a fake embedder."""

from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from job_radar.embed.api import DIMENSIONS, MODEL_NAME, CvError, run_embed
from tests.api.support import Seed
from tests.conftest import MigratedDb
from tests.embed.fakes import FlakyEmbedder, HashingEmbedder
from tests.embed.support import count, put_posting_embedding, scalar, write_cv

pytestmark = pytest.mark.integration

REQUIREMENTS = "Requirements:\n- Python and PostgreSQL experience\n"


@pytest.fixture
def seed(migrated_db: MigratedDb) -> Seed:
    return Seed(migrated_db.owner)


@pytest.fixture
def cv(tmp_path: Path) -> Path:
    return write_cv(tmp_path)


def _open_postings(seed: Seed, number: int) -> list[int]:
    company = seed.company("Acme")
    return [
        seed.posting(company, title=f"Engineer {i}", body=f"Team {i}.\n{REQUIREMENTS}")
        for i in range(number)
    ]


def test_first_run_embeds_the_cv_and_every_open_posting(
    migrated_db: MigratedDb, factory: sessionmaker[Session], seed: Seed, cv: Path
) -> None:
    ids = _open_postings(seed, 3)
    embedder = HashingEmbedder()
    report = run_embed(factory, embedder, cv_path=cv)
    assert report.cv_embedded is True
    assert report.postings_embedded == 3
    assert report.postings_skipped == 0
    assert count(migrated_db.owner, "posting_embedding", "model = :m", m=MODEL_NAME) == 3
    assert count(migrated_db.owner, "profile_embedding", "user_id = :u", u=seed.owner_user()) == 1
    assert (
        scalar(migrated_db.owner, "SELECT min(vector_dims(embedding)) FROM core.posting_embedding")
        == DIMENSIONS
    )
    stored = {
        r[0]
        for r in migrated_db.owner.connect().execute(
            text("SELECT posting_id FROM core.posting_embedding")
        )
    }
    assert stored == set(ids)


def test_the_cv_is_embedded_as_a_query_and_postings_as_passages(
    factory: sessionmaker[Session], seed: Seed, cv: Path
) -> None:
    _open_postings(seed, 2)
    embedder = HashingEmbedder()
    run_embed(factory, embedder, cv_path=cv)
    assert embedder.call_count("query") == 1
    assert len(embedder.texts("query")) == 1
    assert "Python services" in embedder.texts("query")[0]
    assert "Dana" not in embedder.texts("query")[0]
    assert len(embedder.texts("passage")) == 2
    assert all("Python and PostgreSQL" in t for t in embedder.texts("passage"))


def test_a_rerun_skips_everything_and_calls_the_model_not_at_all(
    factory: sessionmaker[Session], seed: Seed, cv: Path
) -> None:
    _open_postings(seed, 3)
    first = HashingEmbedder()
    run_embed(factory, first, cv_path=cv)
    second = HashingEmbedder()
    report = run_embed(factory, second, cv_path=cv)
    assert report.cv_embedded is False
    assert report.postings_embedded == 0
    assert report.postings_skipped == 3
    assert second.calls == []


def test_a_changed_cv_re_embeds_the_profile_only(
    migrated_db: MigratedDb, factory: sessionmaker[Session], seed: Seed, cv: Path
) -> None:
    _open_postings(seed, 2)
    run_embed(factory, HashingEmbedder(), cv_path=cv)
    before = scalar(migrated_db.owner, "SELECT content_hash FROM core.profile_embedding")
    edited = cv.read_text(encoding="utf-8").replace(
        "\\end{document}", "Also: Rust and embedded systems.\n\\end{document}"
    )
    cv.write_text(edited, encoding="utf-8")
    report = run_embed(factory, HashingEmbedder(), cv_path=cv)
    assert report.cv_embedded is True
    assert report.postings_embedded == 0
    assert report.postings_skipped == 2
    assert scalar(migrated_db.owner, "SELECT content_hash FROM core.profile_embedding") != before
    assert count(migrated_db.owner, "profile_embedding") == 1


def test_a_cv_edit_in_a_comment_or_the_header_changes_nothing(
    factory: sessionmaker[Session], seed: Seed, cv: Path
) -> None:
    run_embed(factory, HashingEmbedder(), cv_path=cv)
    cv.write_text(
        cv.read_text(encoding="utf-8").replace("Dana Example", "Dani Sample"), encoding="utf-8"
    )
    assert run_embed(factory, HashingEmbedder(), cv_path=cv).cv_embedded is False


def test_a_changed_posting_title_re_embeds_only_that_posting(
    migrated_db: MigratedDb, factory: sessionmaker[Session], seed: Seed, cv: Path
) -> None:
    ids = _open_postings(seed, 3)
    run_embed(factory, HashingEmbedder(), cv_path=cv)
    seed.run("UPDATE core.posting SET title = 'Staff Rust Engineer' WHERE id = :i", i=ids[1])
    embedder = HashingEmbedder()
    report = run_embed(factory, embedder, cv_path=cv)
    assert report.postings_embedded == 1
    assert report.postings_skipped == 2
    assert len(embedder.texts("passage")) == 1
    assert "Staff Rust Engineer" in embedder.texts("passage")[0]
    assert count(migrated_db.owner, "posting_embedding") == 3


def test_closed_postings_are_not_embedded(
    migrated_db: MigratedDb, factory: sessionmaker[Session], seed: Seed, cv: Path
) -> None:
    company = seed.company("Acme")
    open_id = seed.posting(company, title="Open role", body=REQUIREMENTS)
    closed_id = seed.posting(company, title="Closed role", body=REQUIREMENTS, closed=True)
    embedder = HashingEmbedder()
    report = run_embed(factory, embedder, cv_path=cv)
    assert report.postings_embedded == 1
    assert count(migrated_db.owner, "posting_embedding", "posting_id = :p", p=open_id) == 1
    assert count(migrated_db.owner, "posting_embedding", "posting_id = :p", p=closed_id) == 0
    assert not any("Closed role" in t for t in embedder.texts("passage"))


def test_a_hebrew_posting_is_embedded(
    migrated_db: MigratedDb, factory: sessionmaker[Session], seed: Seed, cv: Path
) -> None:
    company = seed.company("Acme")
    pid = seed.posting(
        company,
        title="מפתח/ת Backend",
        body="עלינו: חברה\nדרישות:\n- ניסיון של שנתיים בפייתון\nיתרונות:\n- קפה\n",
        location="תל אביב",
    )
    embedder = HashingEmbedder()
    run_embed(factory, embedder, cv_path=cv)
    assert count(migrated_db.owner, "posting_embedding", "posting_id = :p", p=pid) == 1
    sent = embedder.texts("passage")[0]
    assert "מפתח/ת Backend" in sent
    assert "ניסיון של שנתיים בפייתון" in sent


def test_a_different_model_re_embeds_everything_and_old_rows_do_not_count(
    migrated_db: MigratedDb, factory: sessionmaker[Session], seed: Seed, cv: Path
) -> None:
    ids = _open_postings(seed, 2)
    run_embed(factory, HashingEmbedder(name="old-model"), cv_path=cv)
    assert count(migrated_db.owner, "posting_embedding", "model = 'old-model'") == 2
    report = run_embed(factory, HashingEmbedder(), cv_path=cv)
    assert report.cv_embedded is True
    assert report.postings_embedded == 2
    assert report.postings_skipped == 0
    for pid in ids:
        assert (
            count(
                migrated_db.owner,
                "posting_embedding",
                "posting_id = :p AND model = :m",
                p=pid,
                m=MODEL_NAME,
            )
            == 1
        )
    assert count(migrated_db.owner, "profile_embedding", "model = :m", m=MODEL_NAME) == 1


def test_a_stale_row_for_another_model_does_not_make_a_posting_count_as_done(
    migrated_db: MigratedDb, factory: sessionmaker[Session], seed: Seed, cv: Path
) -> None:
    (pid,) = _open_postings(seed, 1)
    put_posting_embedding(
        migrated_db.owner,
        pid,
        [1.0] + [0.0] * (DIMENSIONS - 1),
        model="old",
        content_hash="whatever",
    )
    report = run_embed(factory, HashingEmbedder(), cv_path=cv)
    assert report.postings_embedded == 1
    assert count(migrated_db.owner, "posting_embedding", "model = :m", m=MODEL_NAME) == 1


def test_batches_respect_batch_size(factory: sessionmaker[Session], seed: Seed, cv: Path) -> None:
    _open_postings(seed, 5)
    embedder = HashingEmbedder()
    run_embed(factory, embedder, cv_path=cv, batch_size=2)
    sizes = [len(batch) for kind, batch in embedder.calls if kind == "passage"]
    assert sizes == [2, 2, 1]


def test_an_interrupted_run_keeps_the_finished_batches_and_a_rerun_completes_it(
    migrated_db: MigratedDb, factory: sessionmaker[Session], seed: Seed, cv: Path
) -> None:
    _open_postings(seed, 5)
    with pytest.raises(Exception):  # noqa: B017
        run_embed(factory, FlakyEmbedder(fail_on_passage_call=2), cv_path=cv, batch_size=2)
    assert count(migrated_db.owner, "posting_embedding") == 2
    report = run_embed(factory, HashingEmbedder(), cv_path=cv, batch_size=2)
    assert report.postings_embedded == 3
    assert report.postings_skipped == 2
    assert count(migrated_db.owner, "posting_embedding") == 5
    assert count(migrated_db.owner, "profile_embedding") == 1


def test_a_missing_cv_writes_nothing_and_never_calls_the_model(
    migrated_db: MigratedDb, factory: sessionmaker[Session], seed: Seed, tmp_path: Path
) -> None:
    _open_postings(seed, 2)
    embedder = HashingEmbedder()
    with pytest.raises(CvError):
        run_embed(factory, embedder, cv_path=tmp_path / "missing.tex")
    assert embedder.calls == []
    assert count(migrated_db.owner, "posting_embedding") == 0
    assert count(migrated_db.owner, "profile_embedding") == 0


def test_a_cv_error_leaves_earlier_embeddings_untouched(
    migrated_db: MigratedDb, factory: sessionmaker[Session], seed: Seed, cv: Path, tmp_path: Path
) -> None:
    _open_postings(seed, 2)
    run_embed(factory, HashingEmbedder(), cv_path=cv)
    with pytest.raises(CvError):
        run_embed(factory, HashingEmbedder(), cv_path=tmp_path / "gone.tex")
    assert count(migrated_db.owner, "posting_embedding") == 2
    assert count(migrated_db.owner, "profile_embedding") == 1


def test_cv_text_is_never_logged_or_printed(
    factory: sessionmaker[Session],
    seed: Seed,
    cv: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _open_postings(seed, 1)
    caplog.set_level("DEBUG")
    run_embed(factory, HashingEmbedder(), cv_path=cv)
    captured = capsys.readouterr()
    seen = caplog.text + captured.out + captured.err
    for fragment in ("Python services", "Acme Robotics", "Dana", "example.test"):
        assert fragment not in seen


def test_the_user_id_picks_the_profile_row(
    migrated_db: MigratedDb, factory: sessionmaker[Session], seed: Seed, cv: Path
) -> None:
    other = seed.other_user()
    run_embed(factory, HashingEmbedder(), cv_path=cv, user_id=other)
    assert count(migrated_db.owner, "profile_embedding", "user_id = :u", u=other) == 1
    assert count(migrated_db.owner, "profile_embedding", "user_id = :u", u=seed.owner_user()) == 0
