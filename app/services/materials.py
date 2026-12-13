"""Oktatoi anyagok: link, videolink vagy feltoltott fajl.

A P0 korben a feltoltott fajl tipusu anyag ugyanazon a bemeneti kapun megy at,
mint a jegyzet, de **nem** kerul worker-feldolgozasra: oktatoi anyagbol nem
keszul szovegkivonat es preview. Ez tudatos hatokor-vagas (lasd 05-scope).
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import NotFoundError, ValidationError
from app.models import Course, Material, MaterialType

ALLOWED_SCHEMES = ("http://", "https://")


def validate_url(url: str | None, material_type: MaterialType) -> str | None:
    if material_type is MaterialType.FILE:
        return None
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValidationError(
            "Link es video tipusnal a cim megadasa kotelezo.",
            field_errors={"url": "Add meg a hivatkozast."},
        )
    if not cleaned.lower().startswith(ALLOWED_SCHEMES):
        raise ValidationError(
            "A hivatkozas http:// vagy https:// cimmel kezdodjon.",
            field_errors={"url": "Csak http:// vagy https:// cim adhato meg."},
        )
    return cleaned[:1000]


async def get_material(session: AsyncSession, material_id: uuid.UUID) -> Material:
    material = await session.get(Material, material_id)
    if material is None:
        raise NotFoundError("Nincs ilyen oktatoi anyag.")
    return material


async def list_materials(session: AsyncSession, course_id: uuid.UUID) -> list[Material]:
    result = await session.execute(
        select(Material)
        .where(Material.course_id == course_id)
        .order_by(Material.position, Material.created_at)
    )
    return list(result.scalars())


async def create_material(
    session: AsyncSession,
    course_id: uuid.UUID,
    *,
    title: str,
    material_type: MaterialType,
    url: str | None = None,
    storage_key: str | None = None,
    mime_type: str | None = None,
    size_bytes: int | None = None,
    source_label: str | None = None,
) -> Material:
    course = await session.get(Course, course_id)
    if course is None:
        raise NotFoundError("Nincs ilyen targy.")

    cleaned_title = title.strip()
    if not cleaned_title:
        raise ValidationError(
            "Az anyag megnevezese kotelezo.",
            field_errors={"title": "Add meg az anyag nevet."},
        )
    cleaned_url = validate_url(url, material_type)
    if material_type is MaterialType.FILE and not storage_key:
        raise ValidationError(
            "Fajl tipusu anyaghoz fajlt kell feltolteni.",
            field_errors={"file": "Valassz fajlt."},
        )

    next_position = int(
        (
            await session.execute(
                select(func.coalesce(func.max(Material.position), -1) + 1).where(
                    Material.course_id == course_id
                )
            )
        ).scalar_one()
    )

    material = Material(
        course_id=course_id,
        title=cleaned_title,
        material_type=material_type,
        url=cleaned_url,
        storage_key=storage_key,
        mime_type=mime_type,
        size_bytes=size_bytes,
        source_label=(source_label or "").strip() or None,
        position=next_position,
    )
    session.add(material)
    await session.flush()
    return material


async def delete_material(session: AsyncSession, material_id: uuid.UUID) -> str | None:
    """Torles; visszaadja a torlendo objektumkulcsot, ha volt fajl."""
    material = await get_material(session, material_id)
    storage_key = material.storage_key
    await session.delete(material)
    await session.flush()
    return storage_key
