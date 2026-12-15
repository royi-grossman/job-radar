"""SQLAlchemy models for the first migration (schemas ``core`` and ``ops``).

Rules used everywhere here:

* Every timestamp is ``timestamptz``; created/seen times default to ``now()``
  on the server.
* Enum-like columns are ``text`` with a ``CHECK`` built from a ``StrEnum``
  (native Postgres enums are painful to change).
* Constraint and index names come from one naming convention, so migrations
  are stable.
* The ``pii`` schema exists but has no tables yet (people tables come later).
"""

from datetime import datetime
from enum import StrEnum
from typing import Any, ClassVar

from sqlalchemy import (
    REAL,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from job_radar.classify.api import RoleFamily
from job_radar.db.vector import Vector
from job_radar.feeds.api import Ats

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

SCHEMAS = ("core", "ops", "pii")

metadata = MetaData(naming_convention=NAMING_CONVENTION)


# Size of the text vectors (multilingual-e5-small).
EMBEDDING_DIMENSIONS = 384


class BoardTier(StrEnum):
    """How often a board is polled: every 30 minutes, 6 hours, daily."""

    FAST = "fast"
    NORMAL = "normal"
    STALE = "stale"


class BoardStatus(StrEnum):
    """Health of a board. ``PAUSED`` is for 403/429 answers."""

    PENDING_REVIEW = "pending_review"
    OK = "ok"
    STALE = "stale"
    UNHEALTHY = "unhealthy"
    PAUSED = "paused"
    OFF = "off"


class RunStatus(StrEnum):
    """Outcome of one source run."""

    RUNNING = "running"
    OK = "ok"
    NOT_MODIFIED = "not_modified"
    FAILED = "failed"
    BLOCKED = "blocked"


def _in_values(column: str, values: type[StrEnum]) -> str:
    """SQL text for ``column IN ('a', 'b', ...)`` from a StrEnum."""
    quoted = ", ".join(f"'{member.value}'" for member in values)
    return f"{column} IN ({quoted})"


_EMPTY_JSON = text("'{}'::jsonb")


class Base(DeclarativeBase):
    metadata = metadata
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
    }


def _id_column() -> Mapped[int]:
    return mapped_column(BigInteger, Identity(), primary_key=True)


class Company(Base):
    """The golden company record. Field winners are noted in ``field_sources``."""

    __tablename__ = "company"
    __table_args__ = ({"schema": "core"},)

    id: Mapped[int] = _id_column()
    company_number: Mapped[str | None] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    name_he: Mapped[str | None] = mapped_column(Text)
    legal_name_he: Mapped[str | None] = mapped_column(Text)
    domain: Mapped[str | None] = mapped_column(Text)
    careers_url: Mapped[str | None] = mapped_column(Text)
    size: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(Text)
    employer_type: Mapped[str | None] = mapped_column(Text)
    registry_status: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool | None] = mapped_column(Boolean)
    watchlisted: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    field_sources: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=_EMPTY_JSON)
    first_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class CompanySourceRow(Base):
    """One source's copy of a company. Never overwritten, only superseded."""

    __tablename__ = "company_source_row"
    __table_args__ = (
        Index(
            "uq_company_source_row_current",
            "source_key",
            "source_ref",
            unique=True,
            postgresql_where=text("is_current"),
        ),
        {"schema": "core"},
    )

    id: Mapped[int] = _id_column()
    company_id: Mapped[int] = mapped_column(ForeignKey("core.company.id"))
    source_key: Mapped[str] = mapped_column(Text)
    source_ref: Mapped[str] = mapped_column(Text)
    version: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    is_current: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class CompanyChange(Base):
    """One field of a company changing value."""

    __tablename__ = "company_change"
    __table_args__ = (Index("ix_company_change_at", "at"), {"schema": "core"})

    id: Mapped[int] = _id_column()
    company_id: Mapped[int] = mapped_column(ForeignKey("core.company.id"))
    source_key: Mapped[str] = mapped_column(Text)
    field: Mapped[str] = mapped_column(Text)
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(server_default=func.now())


class AtsBoard(Base):
    """One job board of a company at a hiring system (ATS)."""

    __tablename__ = "ats_board"
    __table_args__ = (
        UniqueConstraint("ats", "token"),
        CheckConstraint(_in_values("ats", Ats), name="ats"),
        CheckConstraint(_in_values("tier", BoardTier), name="tier"),
        CheckConstraint(_in_values("status", BoardStatus), name="status"),
        {"schema": "core"},
    )

    id: Mapped[int] = _id_column()
    company_id: Mapped[int] = mapped_column(ForeignKey("core.company.id"))
    ats: Mapped[str] = mapped_column(Text)
    token: Mapped[str] = mapped_column(Text)
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=_EMPTY_JSON)
    found_by: Mapped[str] = mapped_column(Text)
    match_score: Mapped[float | None] = mapped_column(REAL)
    etag: Mapped[str | None] = mapped_column(Text)
    tier: Mapped[str] = mapped_column(Text, server_default=BoardTier.NORMAL.value)
    status: Mapped[str] = mapped_column(Text, server_default=BoardStatus.PENDING_REVIEW.value)
    consecutive_failures: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    last_polled_at: Mapped[datetime | None] = mapped_column()
    newest_posting_at: Mapped[datetime | None] = mapped_column()


class Posting(Base):
    """The golden posting, filled by a later merge task."""

    __tablename__ = "posting"
    __table_args__ = ({"schema": "core"},)

    id: Mapped[int] = _id_column()
    company_id: Mapped[int | None] = mapped_column(ForeignKey("core.company.id"))
    title: Mapped[str] = mapped_column(Text)
    location: Mapped[str] = mapped_column(Text, server_default=text("''"))
    in_israel: Mapped[bool | None] = mapped_column(Boolean)
    url: Mapped[str] = mapped_column(Text)
    apply_url: Mapped[str | None] = mapped_column(Text)
    department: Mapped[str | None] = mapped_column(Text)
    body_text: Mapped[str] = mapped_column(Text, server_default=text("''"))
    published_at: Mapped[datetime | None] = mapped_column()
    first_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column()
    field_sources: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=_EMPTY_JSON)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PostingFacts(Base):
    """What the classifier found out about one golden posting (shared, no user)."""

    __tablename__ = "posting_facts"
    __table_args__ = (
        Index("ix_posting_facts_role_family", "role_family"),
        Index("ix_posting_facts_method", "method"),
        {"schema": "core"},
    )

    posting_id: Mapped[int] = mapped_column(ForeignKey("core.posting.id"), primary_key=True)
    role_family: Mapped[str] = mapped_column(Text)
    min_years: Mapped[int | None] = mapped_column(Integer)
    seniority: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    rules_version: Mapped[str] = mapped_column(Text)
    classified_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PostingEmbedding(Base):
    """One posting's text vector for one model (shared, no user)."""

    __tablename__ = "posting_embedding"
    __table_args__ = ({"schema": "core"},)

    posting_id: Mapped[int] = mapped_column(
        ForeignKey("core.posting.id", ondelete="CASCADE"), primary_key=True
    )
    model: Mapped[str] = mapped_column(Text, primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    content_hash: Mapped[str] = mapped_column(Text)
    embedded_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ProfileEmbedding(Base):
    """One user's CV vector for one model."""

    __tablename__ = "profile_embedding"
    __table_args__ = ({"schema": "core"},)

    user_id: Mapped[int] = mapped_column(ForeignKey("core.app_user.id"), primary_key=True)
    model: Mapped[str] = mapped_column(Text, primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    content_hash: Mapped[str] = mapped_column(Text)
    embedded_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AppUser(Base):
    """A person using the app. Only one row exists until logins are built."""

    __tablename__ = "app_user"
    __table_args__ = ({"schema": "core"},)

    id: Mapped[int] = _id_column()
    name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class WatchedCompany(Base):
    """A company a user watches (its boards are polled at the fast tier)."""

    __tablename__ = "watched_company"
    __table_args__ = (Index("ix_watched_company_company_id", "company_id"), {"schema": "core"})

    user_id: Mapped[int] = mapped_column(ForeignKey("core.app_user.id"), primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("core.company.id"), primary_key=True)
    watched_at: Mapped[datetime] = mapped_column(server_default=func.now())


class WatchedPosting(Base):
    """A posting a user added to the watchlist by hand."""

    __tablename__ = "watched_posting"
    __table_args__ = ({"schema": "core"},)

    user_id: Mapped[int] = mapped_column(ForeignKey("core.app_user.id"), primary_key=True)
    posting_id: Mapped[int] = mapped_column(ForeignKey("core.posting.id"), primary_key=True)
    watched_at: Mapped[datetime] = mapped_column(server_default=func.now())


class GoldenLabel(Base):
    """A user's verdict on one posting, kept to measure the classifier."""

    __tablename__ = "golden_label"
    __table_args__ = (
        CheckConstraint("verdict IN ('fit', 'unfit', 'unclear', 'skipped')", name="verdict"),
        CheckConstraint(_in_values("role_family", RoleFamily), name="role_family"),
        CheckConstraint("min_years >= 0", name="min_years"),
        CheckConstraint(
            "verdict = 'skipped' OR role_family IS NOT NULL", name="role_family_required"
        ),
        {"schema": "core"},
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("core.app_user.id"), primary_key=True)
    posting_id: Mapped[int] = mapped_column(ForeignKey("core.posting.id"), primary_key=True)
    verdict: Mapped[str] = mapped_column(Text)
    role_family: Mapped[str | None] = mapped_column(Text)
    min_years: Mapped[int | None] = mapped_column(Integer)
    labelled_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PostingSourceRow(Base):
    """One source's copy of a posting, as received."""

    __tablename__ = "posting_source_row"
    __table_args__ = (
        UniqueConstraint("source_key", "external_id"),
        Index(
            "ix_posting_source_row_open_board",
            "board_id",
            postgresql_where=text("closed_at IS NULL"),
        ),
        {"schema": "core"},
    )

    id: Mapped[int] = _id_column()
    source_key: Mapped[str] = mapped_column(Text)
    external_id: Mapped[str] = mapped_column(Text)
    board_id: Mapped[int | None] = mapped_column(ForeignKey("core.ats_board.id"))
    posting_id: Mapped[int | None] = mapped_column(ForeignKey("core.posting.id"))
    title: Mapped[str] = mapped_column(Text)
    location: Mapped[str] = mapped_column(Text, server_default=text("''"))
    url: Mapped[str] = mapped_column(Text)
    apply_url: Mapped[str | None] = mapped_column(Text)
    body_text: Mapped[str] = mapped_column(Text, server_default=text("''"))
    department: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column()
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    first_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column()
    missed_runs: Mapped[int] = mapped_column(Integer, server_default=text("0"))


class Outbox(Base):
    """One event, written in the caller's transaction; the relay sets ``published_at``."""

    __tablename__ = "outbox"
    __table_args__ = (
        Index("ix_outbox_unpublished", "id", postgresql_where=text("published_at IS NULL")),
        {"schema": "ops"},
    )

    id: Mapped[int] = _id_column()
    topic: Mapped[str] = mapped_column(Text)
    key: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=_EMPTY_JSON)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    published_at: Mapped[datetime | None] = mapped_column()
    # W3C traceparent of the code that wrote the row; the relay passes it on to Kafka.
    trace_context: Mapped[str | None] = mapped_column(Text)


class ProcessedEvent(Base):
    """Marks that a consumer handled an event (``event_id`` is ``ops.outbox.id``)."""

    __tablename__ = "processed_event"
    __table_args__ = ({"schema": "ops"},)

    consumer: Mapped[str] = mapped_column(Text, primary_key=True)
    event_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = mapped_column(server_default=func.now())


class SourceCursor(Base):
    """Where the last run of a source stopped."""

    __tablename__ = "source_cursor"
    __table_args__ = ({"schema": "ops"},)

    source_key: Mapped[str] = mapped_column(Text, primary_key=True)
    cursor: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SourceRun(Base):
    """One run of a source (or of one board)."""

    __tablename__ = "source_run"
    __table_args__ = (
        CheckConstraint(_in_values("status", RunStatus), name="status"),
        {"schema": "ops"},
    )

    id: Mapped[int] = _id_column()
    source_key: Mapped[str] = mapped_column(Text)
    board_id: Mapped[int | None] = mapped_column(ForeignKey("core.ats_board.id"))
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column()
    status: Mapped[str] = mapped_column(Text)
    http_status: Mapped[int | None] = mapped_column(Integer)
    requests: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    items_new: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    items_changed: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    items_closed: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    raw_key: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)


# Indexes with a descending column are attached after the classes, so they use
# real column objects (Alembic can compare these, but not raw SQL text).
Index(
    "ix_posting_open_first_seen_at",
    Posting.first_seen_at.desc(),
    postgresql_where=text("closed_at IS NULL"),
)
Index("ix_company_lower_name_id", func.lower(Company.name), Company.id)
Index("ix_source_run_board_id_started_at", SourceRun.board_id, SourceRun.started_at.desc())


class UserProfile(Base):
    """What one user is looking for; no row means the default profile."""

    __tablename__ = "user_profile"
    __table_args__ = (
        CheckConstraint("min_years >= 0", name="min_years"),
        CheckConstraint("max_years >= 0", name="max_years"),
        CheckConstraint("max_years IS NULL OR min_years <= max_years", name="years_order"),
        {"schema": "core"},
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("core.app_user.id", ondelete="CASCADE"), primary_key=True
    )
    target_families: Mapped[list[str]] = mapped_column(ARRAY(Text))
    seniority: Mapped[list[str]] = mapped_column(ARRAY(Text))
    min_years: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    max_years: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())
