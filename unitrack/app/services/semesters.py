"""Szemeszter-muveletek.

Az "aktiv szemeszter" szandekosan **szarmaztatott** es nem tarolt jelzo: az a
nem archivalt szemeszter, amelynek intervalluma tartalmazza a mai napot; ha
nincs ilyen, a legutobb kezdodott. Igy ket aktiv szemeszter inkonzisztens
allapota eleve nem allhat elo.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import savepoint
from app.errors import ConflictError, NotFoundError, ValidationError
from app.models import Course, Semester

SEMESTER_CODE_RE = re.compile(r"^\d{4}/\d{2}/[12]$")


def validate_code(code: str) -> str:
    cleaned = code.strip()
    if not SEMESTER_CODE_RE.match(cleaned):
        raise ValidationError(
            "A szemeszter kodja 2026/27/1 formatumu legyen.",
            field_errors={"code": "Varhato formatum: 2026/27/1"},
        )
    return cleaned


def validate_period(start: dt.date, end: dt.date) -> None:
    if end <= start:
        raise ValidationError(
            "A szemeszter vege nem lehet a kezdete elott.",
            field_errors={"end_date": "A vege legyen kesobb, mint a kezdete."},
        )
    if (end - start).days > 400:
        raise ValidationError(
            "A szemeszter hossza nem lehet tobb egy evnel.",
            field_errors={"end_date": "Tul hosszu idoszak."},
        )


async def list_semesters(session: AsyncSession, user_id: uuid.UUID) -> list[Semester]:
    result = await session.execute(
        select(Semester).where(Semester.user_id == user_id).order_by(Semester.start_date.desc())
    )
    return list(result.scalars())


async def get_semester(session: AsyncSession, semester_id: uuid.UUID) -> Semester:
    semester = await session.get(Semester, semester_id)
    if semester is None:
        raise NotFoundError("Nincs ilyen szemeszter.")
    return semester


def pick_active(semesters: list[Semester], today: dt.date | None = None) -> Semester | None:
    """A szarmaztatott aktiv szemeszter kivalasztasa."""
    reference = today or dt.date.today()
    candidates = [item for item in semesters if not item.is_archived]
    for item in candidates:
        if item.start_date <= reference <= item.end_date:
            return item
    if not candidates:
        return None
    return max(candidates, key=lambda item: item.start_date)


async def get_active_semester(
    session: AsyncSession, user_id: uuid.UUID, today: dt.date | None = None
) -> Semester | None:
    return pick_active(await list_semesters(session, user_id), today)


async def create_semester(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    code: str,
    start_date: dt.date,
    end_date: dt.date,
    label: str | None = None,
) -> Semester:
    cleaned_code = validate_code(code)
    validate_period(start_date, end_date)

    # Eloellenorzes: a SQLAlchemy 2.x-ben egy elbukott `flush()` a teljes
    # sessiont hasznalhatatlanna teszi (`PendingRollbackError`), meg SAVEPOINT
    # mellett is. Ezert az utkozest SELECT-tel szurjuk ki, es a lenti
    # IntegrityError-ag csak vegso vedelem (versenyhelyzet) marad.
    duplicate = (
        await session.execute(
            select(Semester.id).where(Semester.user_id == user_id, Semester.code == cleaned_code)
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        raise ConflictError(
            f"A(z) {cleaned_code} szemeszter mar szerepel a listan.",
            field_errors={"code": "Ez a szemeszter mar letezik."},
        )

    semester = Semester(
        user_id=user_id,
        code=cleaned_code,
        label=(label or "").strip() or None,
        start_date=start_date,
        end_date=end_date,
    )
    session.add(semester)
    try:
        async with savepoint(session):
            await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(
            f"A(z) {cleaned_code} szemeszter mar szerepel a listan.",
            field_errors={"code": "Ez a szemeszter mar letezik."},
        ) from exc
    return semester


async def update_semester(
    session: AsyncSession,
    semester_id: uuid.UUID,
    *,
    label: str | None = None,
    is_archived: bool | None = None,
) -> Semester:
    semester = await get_semester(session, semester_id)
    if label is not None:
        semester.label = label.strip() or None
    if is_archived is not None:
        semester.is_archived = is_archived
    await session.flush()
    return semester


async def delete_semester(session: AsyncSession, semester_id: uuid.UUID) -> None:
    semester = await get_semester(session, semester_id)
    await session.delete(semester)
    await session.flush()


async def course_counts(
    session: AsyncSession, semester_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[int, int]]:
    """Szemeszterenkent (targyszam, kreditosszeg) - egyetlen aggregalt lekerdezessel."""
    if not semester_ids:
        return {}
    result = await session.execute(
        select(
            Course.semester_id,
            func.count(Course.id),
            func.coalesce(func.sum(Course.credits), 0),
        )
        .where(Course.semester_id.in_(semester_ids))
        .group_by(Course.semester_id)
    )
    return {row[0]: (row[1], row[2]) for row in result.all()}
