"""ORM modellek.

A sema az `docs/architecture.md` "Adatmodell" szakaszat koveti. Ket tudatos elteres:

* a `user` tabla neve `app_user`, mert a `user` a PostgreSQL fenntartott szava
  es idezojelezve minden kezi lekerdezesben hibalehetoseg;
* a MIME-felismeres sajat magic-byte vizsgalattal tortenik (`app/services/files.py`),
  nem `libmagic`-kel, igy nincs rendszerszintu konyvtarfuggoseg a kontenerkepben.

"""

from __future__ import annotations

import datetime as dt
import uuid
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.ids import new_id

if TYPE_CHECKING:
    pass


# --------------------------------------------------------------------------- #
#  Felsorolt tipusok
# --------------------------------------------------------------------------- #
class TokenScope(StrEnum):
    READ = "read"
    WRITE = "write"


class CourseKind(StrEnum):
    LECTURE = "lecture"
    PRACTICE = "practice"


class CourseStatus(StrEnum):
    PLANNED = "planned"
    ACTIVE = "active"
    COMPLETED = "completed"
    DROPPED = "dropped"


class NoteStatus(StrEnum):
    """A jegyzetfeldolgozas allapotgepe - lasd 01-domain-model.md 5.1."""

    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    PARTIAL = "partial"
    FAILED = "failed"
    QUARANTINED = "quarantined"

    @property
    def is_terminal(self) -> bool:
        return self in {NoteStatus.READY, NoteStatus.QUARANTINED}


class MaterialType(StrEnum):
    LINK = "link"
    FILE = "file"
    VIDEO = "video"


class EventKind(StrEnum):
    EXAM = "exam"
    ASSIGNMENT_DUE = "assignment_due"
    CONSULTATION = "consultation"


class EventStatus(StrEnum):
    SCHEDULED = "scheduled"
    DONE = "done"
    MISSED = "missed"
    CANCELLED = "cancelled"


class RepoProvider(StrEnum):
    GITHUB = "github"


class RepoSyncStatus(StrEnum):
    """A kulso integracio allapotgepe - lasd 01-domain-model.md 5.2."""

    PENDING = "pending"
    SYNCING = "syncing"
    OK = "ok"
    STALE = "stale"
    RATE_LIMITED = "rate_limited"
    ERROR = "error"
    NOT_FOUND = "not_found"

    @property
    def is_degraded(self) -> bool:
        """Degradalt: van adat, de nem friss vagy nem sikerult frissiteni."""
        return self in {
            RepoSyncStatus.STALE,
            RepoSyncStatus.RATE_LIMITED,
            RepoSyncStatus.ERROR,
            RepoSyncStatus.NOT_FOUND,
        }


class JobStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


def _enum(enum_cls: type[StrEnum], name: str) -> Enum:
    """Natv PostgreSQL enum az ertekekkel (nem a Python nevekkel)."""
    return Enum(
        enum_cls,
        name=name,
        native_enum=True,
        values_callable=lambda cls: [member.value for member in cls],
    )


# --------------------------------------------------------------------------- #
#  Kozos mixinek
# --------------------------------------------------------------------------- #
def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_id)


def _created_at() -> Mapped[dt.datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


# --------------------------------------------------------------------------- #
#  Entitasok
# --------------------------------------------------------------------------- #
class User(Base):
    """A rendszer egyetlen felhasznaloja (bootstrap hozza letre)."""

    __tablename__ = "app_user"

    id: Mapped[uuid.UUID] = _uuid_pk()
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    ics_feed_token: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[dt.datetime] = _created_at()

    semesters: Mapped[list[Semester]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    api_tokens: Mapped[list[ApiToken]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class ApiToken(Base):
    """API-belepesi pont hitelesitese. A token csak hashelve tarolodik."""

    __tablename__ = "api_token"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    prefix: Mapped[str] = mapped_column(String(8), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    scope: Mapped[TokenScope] = mapped_column(
        _enum(TokenScope, "token_scope"), nullable=False, default=TokenScope.READ
    )
    last_used_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _created_at()

    user: Mapped[User] = relationship(back_populates="api_tokens")

    __table_args__ = (
        Index(
            "ix_api_token_active",
            "user_id",
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )


class Semester(Base):
    __tablename__ = "semester"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    label: Mapped[str | None] = mapped_column(String(200))
    start_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    end_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[dt.datetime] = _created_at()

    user: Mapped[User] = relationship(back_populates="semesters")
    courses: Mapped[list[Course]] = relationship(
        back_populates="semester", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("user_id", "code", name="uq_semester_user_id_code"),
        CheckConstraint("end_date > start_date", name="semester_dates"),
        CheckConstraint(r"code ~ '^\d{4}/\d{2}/[12]$'", name="semester_code_format"),
    )


class Course(Base):
    __tablename__ = "course"

    id: Mapped[uuid.UUID] = _uuid_pk()
    semester_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("semester.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    credits: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    instructor_name: Mapped[str | None] = mapped_column(String(200))
    kind: Mapped[CourseKind] = mapped_column(_enum(CourseKind, "course_kind"), nullable=False)
    status: Mapped[CourseStatus] = mapped_column(
        _enum(CourseStatus, "course_status"), nullable=False, default=CourseStatus.PLANNED
    )
    grade: Mapped[int | None] = mapped_column(SmallInteger)
    created_at: Mapped[dt.datetime] = _created_at()
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    semester: Mapped[Semester] = relationship(back_populates="courses")
    notes: Mapped[list[Note]] = relationship(back_populates="course", cascade="all, delete-orphan")
    materials: Mapped[list[Material]] = relationship(
        back_populates="course", cascade="all, delete-orphan", order_by="Material.position"
    )
    events: Mapped[list[CourseEvent]] = relationship(
        back_populates="course", cascade="all, delete-orphan", order_by="CourseEvent.starts_at"
    )
    repo_links: Mapped[list[RepoLink]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("credits BETWEEN 0 AND 30", name="course_credits_range"),
        CheckConstraint("grade IS NULL OR grade BETWEEN 1 AND 5", name="course_grade_range"),
        Index("uq_course_semester_id_code", "semester_id", func.lower(code), unique=True),
        Index("ix_course_semester_id_status", "semester_id", "status"),
    )


class Note(Base):
    """Sajat jegyzet: feltoltott fajl + a worker altal kinyert metaadat."""

    __tablename__ = "note"

    id: Mapped[uuid.UUID] = _uuid_pk()
    course_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("course.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(400), nullable=False)
    declared_mime: Mapped[str] = mapped_column(String(100), nullable=False)
    detected_mime: Mapped[str | None] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False, unique=True)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer)
    text_excerpt: Mapped[str | None] = mapped_column(Text)
    extracted_text: Mapped[str | None] = mapped_column(Text)
    search_vector: Mapped[str | None] = mapped_column(TSVECTOR)
    preview_key: Mapped[str | None] = mapped_column(String(500))
    processing_status: Mapped[NoteStatus] = mapped_column(
        _enum(NoteStatus, "note_status"), nullable=False, default=NoteStatus.PENDING
    )
    processing_attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("0")
    )
    processing_error: Mapped[str | None] = mapped_column(Text)
    lease_expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = _created_at()

    course: Mapped[Course] = relationship(back_populates="notes")

    __table_args__ = (
        UniqueConstraint("course_id", "checksum_sha256", name="uq_note_course_id_checksum_sha256"),
        CheckConstraint("size_bytes > 0 AND size_bytes <= 26214400", name="note_size_limit"),
        Index("ix_note_course_id_created_at", "course_id", text("created_at DESC")),
        Index(
            "ix_note_unfinished",
            "created_at",
            postgresql_where=text(
                "processing_status IN ('pending', 'processing', 'failed', 'partial')"
            ),
        ),
        Index(
            "ix_note_search_vector",
            "search_vector",
            postgresql_using="gin",
        ),
    )


class Material(Base):
    """Oktatoi anyag: link, videolink vagy feltoltott fajl."""

    __tablename__ = "material"

    id: Mapped[uuid.UUID] = _uuid_pk()
    course_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("course.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    material_type: Mapped[MaterialType] = mapped_column(
        _enum(MaterialType, "material_type"), nullable=False
    )
    url: Mapped[str | None] = mapped_column(String(1000))
    storage_key: Mapped[str | None] = mapped_column(String(500))
    mime_type: Mapped[str | None] = mapped_column(String(100))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    source_label: Mapped[str | None] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    created_at: Mapped[dt.datetime] = _created_at()

    course: Mapped[Course] = relationship(back_populates="materials")

    __table_args__ = (
        CheckConstraint(
            "(material_type = 'file' AND storage_key IS NOT NULL AND url IS NULL)"
            " OR (material_type IN ('link', 'video') AND url IS NOT NULL"
            " AND storage_key IS NULL)",
            name="material_type_payload",
        ),
        CheckConstraint("url IS NULL OR url ~* '^https?://'", name="material_url_scheme"),
        Index("ix_material_course_id_position", "course_id", "position"),
    )


class CourseEvent(Base):
    """Vizsga, beadasi hatarido vagy konzultacio - egy tabla, `kind` enummal."""

    __tablename__ = "course_event"

    id: Mapped[uuid.UUID] = _uuid_pk()
    course_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("course.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[EventKind] = mapped_column(_enum(EventKind, "event_kind"), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    starts_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    all_day: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    location: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[EventStatus] = mapped_column(
        _enum(EventStatus, "event_status"), nullable=False, default=EventStatus.SCHEDULED
    )
    created_at: Mapped[dt.datetime] = _created_at()
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    course: Mapped[Course] = relationship(back_populates="events")

    __table_args__ = (
        CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="event_interval"),
        Index(
            "ix_course_event_upcoming",
            "starts_at",
            postgresql_where=text("status IN ('scheduled', 'missed')"),
        ),
        Index("ix_course_event_course_id_starts_at", "course_id", "starts_at"),
    )


class RepoLink(Base):
    """Gyakorlathoz/projekthez kapcsolt git repo + a GitHub API-bol gyujtott cache."""

    __tablename__ = "repo_link"

    id: Mapped[uuid.UUID] = _uuid_pk()
    course_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("course.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[RepoProvider] = mapped_column(
        _enum(RepoProvider, "repo_provider"), nullable=False, default=RepoProvider.GITHUB
    )
    owner: Mapped[str] = mapped_column(String(100), nullable=False)
    repo: Mapped[str] = mapped_column(String(120), nullable=False)
    html_url: Mapped[str] = mapped_column(String(500), nullable=False)
    label: Mapped[str | None] = mapped_column(String(200))

    sync_status: Mapped[RepoSyncStatus] = mapped_column(
        _enum(RepoSyncStatus, "repo_sync_status"),
        nullable=False,
        default=RepoSyncStatus.PENDING,
    )
    last_synced_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_attempt_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    sync_attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("0")
    )
    next_sync_after: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(50))
    http_etag: Mapped[str | None] = mapped_column(String(200))

    # A legutobbi SIKERES szinkron adatai - hibara soha nem nullazodnak.
    default_branch: Mapped[str | None] = mapped_column(String(200))
    last_commit_sha: Mapped[str | None] = mapped_column(String(40))
    last_commit_message: Mapped[str | None] = mapped_column(String(200))
    last_commit_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    open_issues_count: Mapped[int | None] = mapped_column(Integer)
    languages: Mapped[dict[str, int] | None] = mapped_column(JSONB)
    created_at: Mapped[dt.datetime] = _created_at()

    course: Mapped[Course] = relationship(back_populates="repo_links")

    __table_args__ = (
        Index(
            "uq_repo_link_course_provider_repo",
            "course_id",
            "provider",
            func.lower(owner),
            func.lower(repo),
            unique=True,
        ),
        Index(
            "ix_repo_link_next_sync_after",
            "next_sync_after",
            postgresql_where=text("sync_status <> 'syncing'"),
        ),
    )


class JobRun(Base):
    """Worker futasnaplo: a hiba- es helyreallitasi ut bizonyiteka."""

    __tablename__ = "job_run"

    id: Mapped[uuid.UUID] = _uuid_pk()
    job_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    attempt: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("1"))
    status: Mapped[JobStatus] = mapped_column(
        _enum(JobStatus, "job_status"), nullable=False, default=JobStatus.RUNNING
    )
    started_at: Mapped[dt.datetime] = _created_at()
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    error_class: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(String(1000))
    correlation_id: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (
        Index("ix_job_run_job_type_started_at", "job_type", text("started_at DESC")),
        Index(
            "ix_job_run_entity",
            "entity_type",
            "entity_id",
            text("started_at DESC"),
        ),
        Index(
            "ix_job_run_failed",
            "started_at",
            postgresql_where=text("status = 'failed'"),
        ),
    )


class PendingDeletion(Base):
    """Objektumtar-torlesi munkatabla.

    A HTTP keres nem blokkol az objektumtaron, es annak kiesese nem
    akadalyozza a torlest a felhasznaloi feluleten - a `storage.gc` feladat
    dolgozza fel ezt a sort.
    """

    __tablename__ = "pending_deletion"

    id: Mapped[uuid.UUID] = _uuid_pk()
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    reason: Mapped[str] = mapped_column(String(100), nullable=False, server_default="deleted")
    requested_at: Mapped[dt.datetime] = _created_at()
    deleted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "ix_pending_deletion_open",
            "requested_at",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )
