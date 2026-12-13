"""Attekinto adatok es a rendszer egeszsegjelzoje a feluleten.

A `SystemStatus` nem monitorozasi helyettes: a felhasznalonak szol
("3 jegyzet feldolgozasa nem sikerult"), mig az SLO-k es a riasztasok a
Prometheusban vannak. A ket nezet ugyanabbol az adatbazisallapotbol szarmazik,
igy nem tud ellentmondani egymasnak.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Course,
    CourseStatus,
    Note,
    NoteStatus,
    RepoLink,
    RepoSyncStatus,
    Semester,
)
from app.services import events as events_service


@dataclass(slots=True)
class SystemStatus:
    failed_notes: int = 0
    processing_notes: int = 0
    degraded_repos: int = 0

    @property
    def ok(self) -> bool:
        return self.failed_notes == 0 and self.degraded_repos == 0

    @property
    def has_activity(self) -> bool:
        return self.processing_notes > 0


@dataclass(slots=True)
class DashboardStats:
    semester_count: int = 0
    course_count: int = 0
    credit_total: int = 0
    note_count: int = 0
    events_next_14: int = 0


async def system_status(session: AsyncSession, user_id: uuid.UUID) -> SystemStatus:
    failed = await session.scalar(
        select(func.count(Note.id))
        .join(Course, Course.id == Note.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(
            Semester.user_id == user_id,
            Note.processing_status == NoteStatus.FAILED,
        )
    )
    processing = await session.scalar(
        select(func.count(Note.id))
        .join(Course, Course.id == Note.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(
            Semester.user_id == user_id,
            Note.processing_status.in_([NoteStatus.PENDING, NoteStatus.PROCESSING]),
        )
    )
    degraded_statuses = [status for status in RepoSyncStatus if status.is_degraded]
    degraded = await session.scalar(
        select(func.count(RepoLink.id))
        .join(Course, Course.id == RepoLink.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(Semester.user_id == user_id, RepoLink.sync_status.in_(degraded_statuses))
    )
    return SystemStatus(
        failed_notes=int(failed or 0),
        processing_notes=int(processing or 0),
        degraded_repos=int(degraded or 0),
    )


async def dashboard_stats(session: AsyncSession, user_id: uuid.UUID) -> DashboardStats:
    semester_count = await session.scalar(
        select(func.count(Semester.id)).where(Semester.user_id == user_id)
    )
    course_row = (
        await session.execute(
            select(func.count(Course.id), func.coalesce(func.sum(Course.credits), 0))
            .join(Semester, Semester.id == Course.semester_id)
            .where(Semester.user_id == user_id, Course.status != CourseStatus.DROPPED)
        )
    ).one()
    note_count = await session.scalar(
        select(func.count(Note.id))
        .join(Course, Course.id == Note.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(Semester.user_id == user_id)
    )
    return DashboardStats(
        semester_count=int(semester_count or 0),
        course_count=int(course_row[0] or 0),
        credit_total=int(course_row[1] or 0),
        note_count=int(note_count or 0),
        events_next_14=await events_service.count_upcoming(session, user_id),
    )


async def recent_notes(session: AsyncSession, user_id: uuid.UUID, *, limit: int = 5) -> list[Note]:
    result = await session.execute(
        select(Note)
        .join(Course, Course.id == Note.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(Semester.user_id == user_id)
        .order_by(Note.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars())
