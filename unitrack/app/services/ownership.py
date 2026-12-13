"""Hozzaferes-ellenorzes.

A rendszer egyhasznalos, de az ellenorzes akkor is megtortenik: az azonositok
kitalalhatok (UUIDv7 idorendezett), es egy kesobbi tobbhasznalos valtozatban ez
a reteg valtozatlanul ervenyben marad. Nem talalt es nem sajat eroforras
egyarant **404** - igy a vegpont nem szivarogtat letezesi informaciot.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import NotFoundError
from app.models import Course, CourseEvent, Material, Note, RepoLink, Semester, User


async def owned_semester(session: AsyncSession, user: User, semester_id: uuid.UUID) -> Semester:
    result = await session.execute(
        select(Semester).where(Semester.id == semester_id, Semester.user_id == user.id)
    )
    semester = result.scalar_one_or_none()
    if semester is None:
        raise NotFoundError("Nincs ilyen szemeszter.")
    return semester


async def owned_course(session: AsyncSession, user: User, course_id: uuid.UUID) -> Course:
    result = await session.execute(
        select(Course)
        .join(Semester, Semester.id == Course.semester_id)
        .where(Course.id == course_id, Semester.user_id == user.id)
    )
    course = result.scalar_one_or_none()
    if course is None:
        raise NotFoundError("Nincs ilyen targy.")
    return course


async def owned_note(session: AsyncSession, user: User, note_id: uuid.UUID) -> Note:
    result = await session.execute(
        select(Note)
        .join(Course, Course.id == Note.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(Note.id == note_id, Semester.user_id == user.id)
    )
    note = result.scalar_one_or_none()
    if note is None:
        raise NotFoundError("Nincs ilyen jegyzet.")
    return note


async def owned_event(session: AsyncSession, user: User, event_id: uuid.UUID) -> CourseEvent:
    result = await session.execute(
        select(CourseEvent)
        .join(Course, Course.id == CourseEvent.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(CourseEvent.id == event_id, Semester.user_id == user.id)
    )
    event = result.scalar_one_or_none()
    if event is None:
        raise NotFoundError("Nincs ilyen esemeny.")
    return event


async def owned_material(session: AsyncSession, user: User, material_id: uuid.UUID) -> Material:
    result = await session.execute(
        select(Material)
        .join(Course, Course.id == Material.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(Material.id == material_id, Semester.user_id == user.id)
    )
    material = result.scalar_one_or_none()
    if material is None:
        raise NotFoundError("Nincs ilyen oktatoi anyag.")
    return material


async def owned_repo_link(session: AsyncSession, user: User, repo_id: uuid.UUID) -> RepoLink:
    result = await session.execute(
        select(RepoLink)
        .join(Course, Course.id == RepoLink.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(RepoLink.id == repo_id, Semester.user_id == user.id)
    )
    repo = result.scalar_one_or_none()
    if repo is None:
        raise NotFoundError("Nincs ilyen repo hivatkozas.")
    return repo
