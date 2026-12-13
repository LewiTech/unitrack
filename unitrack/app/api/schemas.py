"""API be- es kimeneti semak (Pydantic v2).

A kimeneti semak szandekosan nem az ORM modellek: az API szerzodes es az
adatbazis-sema kulon fejlodhet, es a `extracted_text` tipusu belso mezok nem
szivarognak ki.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models import (
    CourseKind,
    CourseStatus,
    EventKind,
    EventStatus,
    MaterialType,
    NoteStatus,
    RepoSyncStatus,
    TokenScope,
)

Code = Annotated[str, Field(min_length=1, max_length=32)]
Title = Annotated[str, Field(min_length=1, max_length=300)]


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


# --------------------------------------------------------------------------- #
#  Szemeszter
# --------------------------------------------------------------------------- #
class SemesterCreate(ApiModel):
    code: Annotated[str, Field(pattern=r"^\d{4}/\d{2}/[12]$", examples=["2026/27/1"])]
    start_date: dt.date
    end_date: dt.date
    label: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _check_period(self) -> Self:
        if self.end_date <= self.start_date:
            raise ValueError("A szemeszter vege legyen kesobb, mint a kezdete.")
        return self


class SemesterUpdate(ApiModel):
    label: str | None = Field(default=None, max_length=200)
    is_archived: bool | None = None


class SemesterOut(ApiModel):
    id: uuid.UUID
    code: str
    label: str | None
    start_date: dt.date
    end_date: dt.date
    is_archived: bool
    created_at: dt.datetime


class SemesterSummaryOut(SemesterOut):
    course_count: int = 0
    credit_total: int = 0
    is_active: bool = False


# --------------------------------------------------------------------------- #
#  Targy
# --------------------------------------------------------------------------- #
class CourseCreate(ApiModel):
    code: Code
    title: Title
    credits: Annotated[int, Field(ge=0, le=30)]
    kind: CourseKind
    instructor_name: str | None = Field(default=None, max_length=200)
    status: CourseStatus = CourseStatus.PLANNED


class CourseUpdate(ApiModel):
    title: Title | None = None
    credits: Annotated[int, Field(ge=0, le=30)] | None = None
    kind: CourseKind | None = None
    status: CourseStatus | None = None
    instructor_name: str | None = Field(default=None, max_length=200)
    grade: Annotated[int, Field(ge=1, le=5)] | None = None


class CourseOut(ApiModel):
    id: uuid.UUID
    semester_id: uuid.UUID
    code: str
    title: str
    credits: int
    kind: CourseKind
    status: CourseStatus
    instructor_name: str | None
    grade: int | None
    created_at: dt.datetime


class CourseSummaryOut(CourseOut):
    note_count: int = 0
    event_count: int = 0
    repo_count: int = 0


# --------------------------------------------------------------------------- #
#  Jegyzet
# --------------------------------------------------------------------------- #
class NoteOut(ApiModel):
    id: uuid.UUID
    course_id: uuid.UUID
    title: str
    original_filename: str
    declared_mime: str
    detected_mime: str | None
    size_bytes: int
    page_count: int | None
    text_excerpt: str | None
    processing_status: NoteStatus
    processing_attempts: int
    processing_error: str | None
    has_preview: bool = False
    processed_at: dt.datetime | None
    created_at: dt.datetime

    @classmethod
    def from_note(cls, note: object) -> NoteOut:
        model = cls.model_validate(note)
        model.has_preview = bool(getattr(note, "preview_key", None))
        return model


class NoteUpdate(ApiModel):
    title: Title


# --------------------------------------------------------------------------- #
#  Oktatoi anyag
# --------------------------------------------------------------------------- #
class MaterialCreate(ApiModel):
    title: Title
    material_type: MaterialType
    url: str | None = Field(default=None, max_length=1000)
    source_label: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _check_payload(self) -> Self:
        if self.material_type in {MaterialType.LINK, MaterialType.VIDEO} and not self.url:
            raise ValueError("Link es video tipusnal az url megadasa kotelezo.")
        if self.material_type is MaterialType.FILE:
            raise ValueError("Fajl tipusu anyagot a /materials/upload vegponton kell feltolteni.")
        return self


class MaterialOut(ApiModel):
    id: uuid.UUID
    course_id: uuid.UUID
    title: str
    material_type: MaterialType
    url: str | None
    mime_type: str | None
    size_bytes: int | None
    source_label: str | None
    position: int
    created_at: dt.datetime


# --------------------------------------------------------------------------- #
#  Esemeny
# --------------------------------------------------------------------------- #
class EventCreate(ApiModel):
    title: Title
    starts_at: dt.datetime
    kind: EventKind | None = None
    ends_at: dt.datetime | None = None
    all_day: bool = False
    location: str | None = Field(default=None, max_length=200)
    description: str | None = None


class EventUpdate(ApiModel):
    title: Title | None = None
    starts_at: dt.datetime | None = None
    ends_at: dt.datetime | None = None
    kind: EventKind | None = None
    status: EventStatus | None = None
    location: str | None = Field(default=None, max_length=200)
    description: str | None = None


class EventOut(ApiModel):
    id: uuid.UUID
    course_id: uuid.UUID
    kind: EventKind
    title: str
    starts_at: dt.datetime
    ends_at: dt.datetime | None
    all_day: bool
    location: str | None
    description: str | None
    status: EventStatus
    created_at: dt.datetime


class UpcomingEventOut(EventOut):
    course_code: str
    course_title: str
    days_until: int
    is_overdue: bool


# --------------------------------------------------------------------------- #
#  Repo hivatkozas
# --------------------------------------------------------------------------- #
class RepoLinkCreate(ApiModel):
    url: Annotated[str, Field(min_length=3, max_length=500)]
    label: str | None = Field(default=None, max_length=200)


class RepoLinkOut(ApiModel):
    id: uuid.UUID
    course_id: uuid.UUID
    owner: str
    repo: str
    html_url: str
    label: str | None
    sync_status: RepoSyncStatus
    last_synced_at: dt.datetime | None
    last_error_code: str | None
    default_branch: str | None
    last_commit_sha: str | None
    last_commit_message: str | None
    last_commit_at: dt.datetime | None
    open_issues_count: int | None
    languages: dict[str, int] | None
    is_degraded: bool = False

    @classmethod
    def from_repo(cls, repo: object) -> RepoLinkOut:
        model = cls.model_validate(repo)
        status = getattr(repo, "sync_status", None)
        model.is_degraded = bool(getattr(status, "is_degraded", False))
        return model


# --------------------------------------------------------------------------- #
#  Kereses, tokenek, naplo
# --------------------------------------------------------------------------- #
class SearchHitOut(ApiModel):
    note_id: uuid.UUID
    course_id: uuid.UUID
    course_code: str
    note_title: str
    headline: str
    rank: float


class TokenCreate(ApiModel):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    scope: TokenScope = TokenScope.READ
    expires_in_days: Annotated[int, Field(ge=1, le=365)] | None = None


class TokenOut(ApiModel):
    id: uuid.UUID
    name: str
    prefix: str
    scope: TokenScope
    last_used_at: dt.datetime | None
    expires_at: dt.datetime | None
    created_at: dt.datetime


class TokenCreatedOut(TokenOut):
    token: str = Field(description="A nyers token - csak most jelenik meg egyszer.")


class JobRunOut(ApiModel):
    id: uuid.UUID
    job_type: str
    entity_type: str | None
    entity_id: uuid.UUID | None
    attempt: int
    status: str
    started_at: dt.datetime
    finished_at: dt.datetime | None
    duration_ms: int | None
    error_class: str | None
    error_message: str | None
    correlation_id: str | None


class MeOut(ApiModel):
    id: uuid.UUID
    email: str
    display_name: str
    scope: TokenScope


class StatusOut(ApiModel):
    failed_notes: int
    processing_notes: int
    degraded_repos: int
    ok: bool
