"""REST: szemeszterek, targyak, esemenyek, oktatoi anyagok."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.schemas import (
    CourseCreate,
    CourseOut,
    CourseSummaryOut,
    CourseUpdate,
    EventCreate,
    EventOut,
    EventUpdate,
    MaterialCreate,
    MaterialOut,
    SemesterCreate,
    SemesterSummaryOut,
    SemesterUpdate,
    UpcomingEventOut,
)
from app.deps import CsrfGuard, CurrentUser, SessionDep, WriteUser
from app.models import CourseKind, CourseStatus
from app.services import courses as courses_service
from app.services import events as events_service
from app.services import materials as materials_service
from app.services import ownership
from app.services import semesters as semesters_service

router = APIRouter()


# --------------------------------------------------------------------------- #
#  Szemeszterek
# --------------------------------------------------------------------------- #
@router.get("/semesters", response_model=list[SemesterSummaryOut], tags=["szemeszter"])
async def list_semesters(session: SessionDep, user: CurrentUser) -> list[SemesterSummaryOut]:
    semesters = await semesters_service.list_semesters(session, user.id)
    counts = await semesters_service.course_counts(session, [item.id for item in semesters])
    active = semesters_service.pick_active(semesters)
    result: list[SemesterSummaryOut] = []
    for semester in semesters:
        course_count, credit_total = counts.get(semester.id, (0, 0))
        summary = SemesterSummaryOut.model_validate(semester)
        summary.course_count = int(course_count)
        summary.credit_total = int(credit_total)
        summary.is_active = active is not None and active.id == semester.id
        result.append(summary)
    return result


@router.post(
    "/semesters",
    response_model=SemesterSummaryOut,
    status_code=status.HTTP_201_CREATED,
    tags=["szemeszter"],
)
async def create_semester(
    payload: SemesterCreate, session: SessionDep, user: WriteUser, _: CsrfGuard
) -> SemesterSummaryOut:
    semester = await semesters_service.create_semester(
        session,
        user.id,
        code=payload.code,
        start_date=payload.start_date,
        end_date=payload.end_date,
        label=payload.label,
    )
    return SemesterSummaryOut.model_validate(semester)


@router.get("/semesters/{semester_id}", response_model=SemesterSummaryOut, tags=["szemeszter"])
async def get_semester(
    semester_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> SemesterSummaryOut:
    semester = await ownership.owned_semester(session, user, semester_id)
    summary = SemesterSummaryOut.model_validate(semester)
    counts = await semesters_service.course_counts(session, [semester.id])
    summary.course_count, summary.credit_total = (
        int(counts.get(semester.id, (0, 0))[0]),
        int(counts.get(semester.id, (0, 0))[1]),
    )
    return summary


@router.patch("/semesters/{semester_id}", response_model=SemesterSummaryOut, tags=["szemeszter"])
async def update_semester(
    semester_id: uuid.UUID,
    payload: SemesterUpdate,
    session: SessionDep,
    user: WriteUser,
    _: CsrfGuard,
) -> SemesterSummaryOut:
    await ownership.owned_semester(session, user, semester_id)
    semester = await semesters_service.update_semester(
        session, semester_id, label=payload.label, is_archived=payload.is_archived
    )
    return SemesterSummaryOut.model_validate(semester)


@router.delete(
    "/semesters/{semester_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["szemeszter"],
)
async def delete_semester(
    semester_id: uuid.UUID, session: SessionDep, user: WriteUser, _: CsrfGuard
) -> None:
    await ownership.owned_semester(session, user, semester_id)
    await semesters_service.delete_semester(session, semester_id)


# --------------------------------------------------------------------------- #
#  Targyak
# --------------------------------------------------------------------------- #
@router.get(
    "/semesters/{semester_id}/courses",
    response_model=list[CourseSummaryOut],
    tags=["targy"],
)
async def list_courses(
    semester_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    course_status: Annotated[CourseStatus | None, Query(alias="status")] = None,
    kind: Annotated[CourseKind | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> list[CourseSummaryOut]:
    await ownership.owned_semester(session, user, semester_id)
    aggregates = await courses_service.list_course_aggregates(
        session, semester_id, status=course_status, kind=kind, query=q
    )
    result: list[CourseSummaryOut] = []
    for item in aggregates:
        summary = CourseSummaryOut.model_validate(item.course)
        summary.note_count = item.note_count
        summary.event_count = item.event_count
        summary.repo_count = item.repo_count
        result.append(summary)
    return result


@router.post(
    "/semesters/{semester_id}/courses",
    response_model=CourseOut,
    status_code=status.HTTP_201_CREATED,
    tags=["targy"],
)
async def create_course(
    semester_id: uuid.UUID,
    payload: CourseCreate,
    session: SessionDep,
    user: WriteUser,
    _: CsrfGuard,
) -> CourseOut:
    await ownership.owned_semester(session, user, semester_id)
    course = await courses_service.create_course(
        session,
        semester_id,
        code=payload.code,
        title=payload.title,
        credits=payload.credits,
        kind=payload.kind,
        instructor_name=payload.instructor_name,
        status=payload.status,
    )
    return CourseOut.model_validate(course)


@router.get("/courses/{course_id}", response_model=CourseOut, tags=["targy"])
async def get_course(course_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> CourseOut:
    course = await ownership.owned_course(session, user, course_id)
    return CourseOut.model_validate(course)


@router.patch("/courses/{course_id}", response_model=CourseOut, tags=["targy"])
async def update_course(
    course_id: uuid.UUID,
    payload: CourseUpdate,
    session: SessionDep,
    user: WriteUser,
    _: CsrfGuard,
) -> CourseOut:
    await ownership.owned_course(session, user, course_id)
    course = await courses_service.update_course(
        session,
        course_id,
        title=payload.title,
        credits=payload.credits,
        instructor_name=payload.instructor_name,
        kind=payload.kind,
        status=payload.status,
        grade=payload.grade,
        grade_provided="grade" in payload.model_fields_set,
    )
    return CourseOut.model_validate(course)


@router.delete("/courses/{course_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["targy"])
async def delete_course(
    course_id: uuid.UUID, session: SessionDep, user: WriteUser, _: CsrfGuard
) -> None:
    await ownership.owned_course(session, user, course_id)
    await courses_service.delete_course(session, course_id)


# --------------------------------------------------------------------------- #
#  Esemenyek
# --------------------------------------------------------------------------- #
@router.get("/events/upcoming", response_model=list[UpcomingEventOut], tags=["esemeny"])
async def upcoming_events(
    session: SessionDep,
    user: CurrentUser,
    days: Annotated[int, Query(ge=1, le=120)] = 14,
) -> list[UpcomingEventOut]:
    items = await events_service.list_upcoming(session, user.id, days=days)
    result: list[UpcomingEventOut] = []
    for item in items:
        base = EventOut.model_validate(item.event)
        result.append(
            UpcomingEventOut(
                **base.model_dump(),
                course_code=item.course.code,
                course_title=item.course.title,
                days_until=item.days_until,
                is_overdue=item.is_overdue,
            )
        )
    return result


@router.get("/courses/{course_id}/events", response_model=list[EventOut], tags=["esemeny"])
async def list_events(
    course_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> list[EventOut]:
    await ownership.owned_course(session, user, course_id)
    events = await events_service.list_events(session, course_id)
    return [EventOut.model_validate(event) for event in events]


@router.post(
    "/courses/{course_id}/events",
    response_model=EventOut,
    status_code=status.HTTP_201_CREATED,
    tags=["esemeny"],
)
async def create_event(
    course_id: uuid.UUID,
    payload: EventCreate,
    session: SessionDep,
    user: WriteUser,
    _: CsrfGuard,
) -> EventOut:
    await ownership.owned_course(session, user, course_id)
    event = await events_service.create_event(
        session,
        course_id,
        title=payload.title,
        starts_at=payload.starts_at,
        kind=payload.kind,
        ends_at=payload.ends_at,
        all_day=payload.all_day,
        location=payload.location,
        description=payload.description,
    )
    return EventOut.model_validate(event)


@router.patch("/events/{event_id}", response_model=EventOut, tags=["esemeny"])
async def update_event(
    event_id: uuid.UUID,
    payload: EventUpdate,
    session: SessionDep,
    user: WriteUser,
    _: CsrfGuard,
) -> EventOut:
    await ownership.owned_event(session, user, event_id)
    event = await events_service.update_event(
        session,
        event_id,
        title=payload.title,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        location=payload.location,
        description=payload.description,
        kind=payload.kind,
        status=payload.status,
    )
    return EventOut.model_validate(event)


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["esemeny"])
async def delete_event(
    event_id: uuid.UUID, session: SessionDep, user: WriteUser, _: CsrfGuard
) -> None:
    await ownership.owned_event(session, user, event_id)
    await events_service.delete_event(session, event_id)


# --------------------------------------------------------------------------- #
#  Oktatoi anyagok
# --------------------------------------------------------------------------- #
@router.get("/courses/{course_id}/materials", response_model=list[MaterialOut], tags=["anyag"])
async def list_materials(
    course_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> list[MaterialOut]:
    await ownership.owned_course(session, user, course_id)
    materials = await materials_service.list_materials(session, course_id)
    return [MaterialOut.model_validate(item) for item in materials]


@router.post(
    "/courses/{course_id}/materials",
    response_model=MaterialOut,
    status_code=status.HTTP_201_CREATED,
    tags=["anyag"],
)
async def create_material(
    course_id: uuid.UUID,
    payload: MaterialCreate,
    session: SessionDep,
    user: WriteUser,
    _: CsrfGuard,
) -> MaterialOut:
    await ownership.owned_course(session, user, course_id)
    material = await materials_service.create_material(
        session,
        course_id,
        title=payload.title,
        material_type=payload.material_type,
        url=payload.url,
        source_label=payload.source_label,
    )
    return MaterialOut.model_validate(material)


@router.delete("/materials/{material_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["anyag"])
async def delete_material(
    material_id: uuid.UUID, session: SessionDep, user: WriteUser, _: CsrfGuard
) -> None:
    await ownership.owned_material(session, user, material_id)
    storage_key = await materials_service.delete_material(session, material_id)
    if storage_key:
        from app.models import PendingDeletion

        session.add(PendingDeletion(storage_key=storage_key, reason="material_deleted"))
