"""Vizsgak, beadasi hataridok es konzultaciok.

A targy tipusa csak az alapertelmezett esemenytipust adja (eloadas -> vizsga,
gyakorlat -> beadasi hatarido). Ez **soft szabaly**: a felhasznalo
felulirhatja, mert a valosagban gyakorlathoz is tartozhat ZH.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import NotFoundError, ValidationError
from app.models import Course, CourseEvent, CourseKind, EventKind, EventStatus, Semester


@dataclass(slots=True)
class UpcomingItem:
    event: CourseEvent
    course: Course
    days_until: int
    is_overdue: bool


def default_kind_for(course_kind: CourseKind) -> EventKind:
    return EventKind.EXAM if course_kind is CourseKind.LECTURE else EventKind.ASSIGNMENT_DUE


async def get_event(session: AsyncSession, event_id: uuid.UUID) -> CourseEvent:
    event = await session.get(CourseEvent, event_id)
    if event is None:
        raise NotFoundError("Nincs ilyen esemeny.")
    return event


async def list_events(session: AsyncSession, course_id: uuid.UUID) -> list[CourseEvent]:
    result = await session.execute(
        select(CourseEvent)
        .where(CourseEvent.course_id == course_id)
        .order_by(CourseEvent.starts_at)
    )
    return list(result.scalars())


async def create_event(
    session: AsyncSession,
    course_id: uuid.UUID,
    *,
    title: str,
    starts_at: dt.datetime,
    kind: EventKind | None = None,
    ends_at: dt.datetime | None = None,
    all_day: bool = False,
    location: str | None = None,
    description: str | None = None,
) -> CourseEvent:
    course = await session.get(Course, course_id)
    if course is None:
        raise NotFoundError("Nincs ilyen targy.")

    cleaned_title = title.strip()
    if not cleaned_title:
        raise ValidationError(
            "Az esemeny megnevezese kotelezo.",
            field_errors={"title": "Add meg az esemeny nevet."},
        )
    if ends_at is not None and ends_at <= starts_at:
        raise ValidationError(
            "A befejezes nem lehet a kezdes elott.",
            field_errors={"ends_at": "Legyen kesobb, mint a kezdes."},
        )

    event = CourseEvent(
        course_id=course_id,
        kind=kind or default_kind_for(course.kind),
        title=cleaned_title,
        starts_at=starts_at,
        ends_at=ends_at,
        all_day=all_day,
        location=(location or "").strip() or None,
        description=(description or "").strip() or None,
    )
    session.add(event)
    await session.flush()
    return event


async def update_event(
    session: AsyncSession,
    event_id: uuid.UUID,
    *,
    title: str | None = None,
    starts_at: dt.datetime | None = None,
    ends_at: dt.datetime | None = None,
    location: str | None = None,
    description: str | None = None,
    kind: EventKind | None = None,
    status: EventStatus | None = None,
) -> CourseEvent:
    event = await get_event(session, event_id)
    if title is not None and title.strip():
        event.title = title.strip()
    if starts_at is not None:
        event.starts_at = starts_at
    if ends_at is not None:
        event.ends_at = ends_at
    if location is not None:
        event.location = location.strip() or None
    if description is not None:
        event.description = description.strip() or None
    if kind is not None:
        event.kind = kind
    if status is not None:
        event.status = status
    if event.ends_at is not None and event.ends_at <= event.starts_at:
        raise ValidationError(
            "A befejezes nem lehet a kezdes elott.",
            field_errors={"ends_at": "Legyen kesobb, mint a kezdes."},
        )
    await session.flush()
    return event


async def delete_event(session: AsyncSession, event_id: uuid.UUID) -> None:
    event = await get_event(session, event_id)
    await session.delete(event)
    await session.flush()


async def list_upcoming(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    days: int = 14,
    now: dt.datetime | None = None,
    include_overdue: bool = True,
) -> list[UpcomingItem]:
    """A dashboard "kovetkezo 14 nap" panelje: szemesztereken atnyulo idorend."""
    reference = now or dt.datetime.now(dt.UTC)
    horizon = reference + dt.timedelta(days=days)
    lower = reference - dt.timedelta(days=7) if include_overdue else reference

    result = await session.execute(
        select(CourseEvent, Course)
        .join(Course, Course.id == CourseEvent.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(
            Semester.user_id == user_id,
            CourseEvent.status.in_([EventStatus.SCHEDULED, EventStatus.MISSED]),
            CourseEvent.starts_at >= lower,
            CourseEvent.starts_at <= horizon,
        )
        .order_by(CourseEvent.starts_at)
    )
    items: list[UpcomingItem] = []
    for event, course in result.all():
        delta = event.starts_at - reference
        items.append(
            UpcomingItem(
                event=event,
                course=course,
                days_until=delta.days if delta.days >= 0 else -((-delta).days + 1),
                is_overdue=event.starts_at < reference,
            )
        )
    return items


async def mark_missed(session: AsyncSession, now: dt.datetime | None = None) -> int:
    """Napi feladat: az egy napnal regebbi, meg mindig tervezett esemenyek elmaradtak."""
    reference = (now or dt.datetime.now(dt.UTC)) - dt.timedelta(days=1)
    result = await session.execute(
        select(CourseEvent).where(
            CourseEvent.status == EventStatus.SCHEDULED,
            CourseEvent.starts_at < reference,
        )
    )
    events = list(result.scalars())
    for event in events:
        event.status = EventStatus.MISSED
    await session.flush()
    return len(events)


async def count_upcoming(session: AsyncSession, user_id: uuid.UUID, *, days: int = 14) -> int:
    reference = dt.datetime.now(dt.UTC)
    result = await session.execute(
        select(func.count(CourseEvent.id))
        .join(Course, Course.id == CourseEvent.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(
            Semester.user_id == user_id,
            CourseEvent.status == EventStatus.SCHEDULED,
            CourseEvent.starts_at >= reference,
            CourseEvent.starts_at <= reference + dt.timedelta(days=days),
        )
    )
    return int(result.scalar_one())
