"""Targy-muveletek es a szemeszter nezet aggregalasai."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import Select, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import savepoint
from app.errors import ConflictError, NotFoundError, ValidationError
from app.models import (
    Course,
    CourseEvent,
    CourseKind,
    CourseStatus,
    EventStatus,
    Note,
    RepoLink,
    Semester,
)


@dataclass(slots=True)
class CourseAggregate:
    course: Course
    note_count: int
    event_count: int
    repo_count: int
    next_event: CourseEvent | None


def validate_credits(credits: int) -> int:
    if not 0 <= credits <= 30:
        raise ValidationError(
            "A kreditszam 0 es 30 kozott lehet.",
            field_errors={"credits": "0 es 30 kozotti szam."},
        )
    return credits


def validate_grade(grade: int | None, status: CourseStatus) -> int | None:
    if grade is not None and not 1 <= grade <= 5:
        raise ValidationError(
            "A jegy 1 es 5 kozott lehet.", field_errors={"grade": "1 es 5 kozotti szam."}
        )
    if status is CourseStatus.COMPLETED and grade is None:
        # Szandekosan nem DB CHECK: lehet "alairas megszerezve" eset is, ezert
        # csak az allapotvaltasnal kerjuk be.
        raise ValidationError(
            "Teljesitett targyhoz add meg a jegyet.",
            field_errors={"grade": "Teljesitett targynal kotelezo."},
        )
    return grade


async def get_course(session: AsyncSession, course_id: uuid.UUID) -> Course:
    course = await session.get(Course, course_id)
    if course is None:
        raise NotFoundError("Nincs ilyen targy.")
    return course


async def create_course(
    session: AsyncSession,
    semester_id: uuid.UUID,
    *,
    code: str,
    title: str,
    credits: int,
    kind: CourseKind,
    instructor_name: str | None = None,
    status: CourseStatus = CourseStatus.PLANNED,
) -> Course:
    semester = await session.get(Semester, semester_id)
    if semester is None:
        raise NotFoundError("Nincs ilyen szemeszter.")

    cleaned_code = code.strip()
    cleaned_title = title.strip()
    field_errors: dict[str, str] = {}
    if not cleaned_code:
        field_errors["code"] = "A targykod megadasa kotelezo."
    if not cleaned_title:
        field_errors["title"] = "A targy nevenek megadasa kotelezo."
    if field_errors:
        raise ValidationError("Hianyzo adatok.", field_errors=field_errors)
    validate_credits(credits)

    # Eloellenorzes - lasd a semesters.py-ban reszletezett indoklast.
    duplicate = (
        await session.execute(
            select(Course.id).where(
                Course.semester_id == semester_id,
                func.lower(Course.code) == cleaned_code.lower(),
            )
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        raise ConflictError(
            f"A(z) {cleaned_code} targy mar szerepel ebben a szemeszterben.",
            field_errors={"code": "Ez a targykod mar hasznalatban van."},
        )

    course = Course(
        semester_id=semester_id,
        code=cleaned_code,
        title=cleaned_title,
        credits=credits,
        kind=kind,
        status=status,
        instructor_name=(instructor_name or "").strip() or None,
    )
    session.add(course)
    try:
        async with savepoint(session):
            await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(
            f"A(z) {cleaned_code} targy mar szerepel ebben a szemeszterben.",
            field_errors={"code": "Ez a targykod mar hasznalatban van."},
        ) from exc
    return course


async def update_course(
    session: AsyncSession,
    course_id: uuid.UUID,
    *,
    title: str | None = None,
    credits: int | None = None,
    instructor_name: str | None = None,
    kind: CourseKind | None = None,
    status: CourseStatus | None = None,
    grade: int | None = None,
    grade_provided: bool = False,
) -> Course:
    course = await get_course(session, course_id)
    if title is not None:
        course.title = title.strip() or course.title
    if credits is not None:
        course.credits = validate_credits(credits)
    if instructor_name is not None:
        course.instructor_name = instructor_name.strip() or None
    if kind is not None:
        course.kind = kind
    new_status = status or course.status
    new_grade = grade if grade_provided else course.grade
    course.grade = validate_grade(new_grade, new_status)
    course.status = new_status
    await session.flush()
    return course


async def delete_course(session: AsyncSession, course_id: uuid.UUID) -> None:
    course = await get_course(session, course_id)
    await session.delete(course)
    await session.flush()


def _filtered_query(
    semester_id: uuid.UUID,
    *,
    status: CourseStatus | None,
    kind: CourseKind | None,
    query: str | None,
) -> Select[Course]:
    stmt = select(Course).where(Course.semester_id == semester_id)
    if status is not None:
        stmt = stmt.where(Course.status == status)
    if kind is not None:
        stmt = stmt.where(Course.kind == kind)
    if query:
        pattern = f"%{query.strip()}%"
        stmt = stmt.where(func.concat(Course.code, " ", Course.title).ilike(pattern))
    return stmt.order_by(Course.code)


async def list_course_aggregates(
    session: AsyncSession,
    semester_id: uuid.UUID,
    *,
    status: CourseStatus | None = None,
    kind: CourseKind | None = None,
    query: str | None = None,
) -> list[CourseAggregate]:
    """Targylista a szemeszter nezethez, N+1 lekerdezes nelkul."""
    courses = list(
        (
            await session.execute(
                _filtered_query(semester_id, status=status, kind=kind, query=query)
            )
        ).scalars()
    )
    if not courses:
        return []
    ids = [course.id for course in courses]

    note_counts = dict(
        (
            await session.execute(
                select(Note.course_id, func.count(Note.id))
                .where(Note.course_id.in_(ids))
                .group_by(Note.course_id)
            )
        ).all()
    )
    event_counts = dict(
        (
            await session.execute(
                select(CourseEvent.course_id, func.count(CourseEvent.id))
                .where(CourseEvent.course_id.in_(ids))
                .group_by(CourseEvent.course_id)
            )
        ).all()
    )
    repo_counts = dict(
        (
            await session.execute(
                select(RepoLink.course_id, func.count(RepoLink.id))
                .where(RepoLink.course_id.in_(ids))
                .group_by(RepoLink.course_id)
            )
        ).all()
    )

    next_events: dict[uuid.UUID, CourseEvent] = {}
    upcoming = (
        await session.execute(
            select(CourseEvent)
            .where(
                CourseEvent.course_id.in_(ids),
                CourseEvent.status == EventStatus.SCHEDULED,
            )
            .order_by(CourseEvent.starts_at)
        )
    ).scalars()
    for event in upcoming:
        next_events.setdefault(event.course_id, event)

    return [
        CourseAggregate(
            course=course,
            note_count=int(note_counts.get(course.id, 0)),
            event_count=int(event_counts.get(course.id, 0)),
            repo_count=int(repo_counts.get(course.id, 0)),
            next_event=next_events.get(course.id),
        )
        for course in courses
    ]


async def credit_total(session: AsyncSession, semester_id: uuid.UUID) -> int:
    result = await session.execute(
        select(func.coalesce(func.sum(Course.credits), 0)).where(
            Course.semester_id == semester_id,
            Course.status != CourseStatus.DROPPED,
        )
    )
    return int(result.scalar_one())
