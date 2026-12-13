"""Jegyzetkezeles es a feldolgozasi allapotgep (`note.processing_status`).

Az allapotatmenetek a `docs/architecture.md` 5.1 szakaszat kovetik
(T1-T10). Minden atmenet **itt** van, egyetlen helyen: a worker, az API es a
kezi ujraprobalkozas ugyanezeket a funkciokat hivja, igy az allapotgep nem
tud harom helyen szetcsuszni.

A fajl-eletciklus sorrendje tudatos (lasd 01-domain-model 7. szakasz):
  1. DB rekord `pending` allapotban, elore kiszamolt `storage_key`-jel,
  2. feltoltes az objektumtarba,
  3. commit es sorba allitas.
Ha a 2. lepes elbukik, a tranzakcio visszaall - nincs arva DB rekord.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import forget, savepoint
from app.errors import (
    ConflictError,
    DependencyUnavailableError,
    GoneError,
    NotFoundError,
)
from app.ids import new_id
from app.models import Course, Note, NoteStatus, PendingDeletion, Semester
from app.observability import get_logger, note_processing_latency_seconds, pending_items
from app.services.files import inspect_upload, title_from_filename
from app.storage import ObjectStorage, StorageError

log = get_logger(__name__)

MAX_PROCESSING_ATTEMPTS = 5
LEASE_SECONDS = 120
PARTIAL_BACKFILL_DAYS = 3
EXCERPT_CHARS = 2000


def storage_key_for(course_id: uuid.UUID, note_id: uuid.UUID, extension: str) -> str:
    return f"notes/{course_id}/{note_id}/original{extension}"


def preview_key_for(course_id: uuid.UUID, note_id: uuid.UUID) -> str:
    return f"notes/{course_id}/{note_id}/preview.webp"


def quarantine_key_for(note_id: uuid.UUID, extension: str) -> str:
    return f"quarantine/{note_id}/original{extension}"


# --------------------------------------------------------------------------- #
#  Olvasas
# --------------------------------------------------------------------------- #
async def get_note(session: AsyncSession, note_id: uuid.UUID) -> Note:
    note = await session.get(Note, note_id)
    if note is None:
        raise NotFoundError("Nincs ilyen jegyzet.")
    return note


async def list_notes(session: AsyncSession, course_id: uuid.UUID) -> list[Note]:
    result = await session.execute(
        select(Note).where(Note.course_id == course_id).order_by(Note.created_at.desc())
    )
    return list(result.scalars())


async def list_failed(session: AsyncSession, *, limit: int = 50) -> list[Note]:
    """A "Feldolgozasi hibak" panel adata."""
    result = await session.execute(
        select(Note)
        .where(Note.processing_status.in_([NoteStatus.FAILED, NoteStatus.PARTIAL]))
        .order_by(Note.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars())


async def counts_by_status(session: AsyncSession) -> dict[str, int]:
    result = await session.execute(
        select(Note.processing_status, func.count(Note.id)).group_by(Note.processing_status)
    )
    counts = {status.value: 0 for status in NoteStatus}
    for status, count in result.all():
        key = status.value if hasattr(status, "value") else str(status)
        counts[key] = int(count)
    for key, value in counts.items():
        pending_items.labels(kind="note", status=key).set(value)
    return counts


# --------------------------------------------------------------------------- #
#  T1: letrehozas
# --------------------------------------------------------------------------- #
async def create_note(
    session: AsyncSession,
    storage: ObjectStorage,
    course_id: uuid.UUID,
    *,
    filename: str,
    declared_mime: str | None,
    data: bytes,
    max_bytes: int,
    title: str | None = None,
) -> Note:
    course = await session.get(Course, course_id)
    if course is None:
        raise NotFoundError("Nincs ilyen targy.")

    inspection = inspect_upload(
        data, filename=filename, declared_mime=declared_mime, max_bytes=max_bytes
    )

    existing = (
        await session.execute(
            select(Note).where(
                Note.course_id == course_id,
                Note.checksum_sha256 == inspection.checksum_sha256,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(
            "Ezt a fajlt mar feltoltotted ehhez a targyhoz.",
            extra={"existing_note_id": str(existing.id)},
        )

    note_id = new_id()
    key = storage_key_for(course_id, note_id, inspection.extension)
    note = Note(
        id=note_id,
        course_id=course_id,
        title=(title or "").strip() or title_from_filename(filename),
        original_filename=filename[:400],
        declared_mime=inspection.declared_mime,
        size_bytes=inspection.size_bytes,
        storage_key=key,
        checksum_sha256=inspection.checksum_sha256,
        processing_status=NoteStatus.PENDING,
        processing_attempts=0,
    )
    # A sorrend es a SAVEPOINT egyutt garantalja, hogy ne maradjon arva rekord:
    # ha a feltoltes elbukik, a mentespont visszaallitasa a `note` sort is
    # eltunteti, de a session (es a mar betoltott felhasznalo) ep marad.
    session.add(note)
    try:
        async with savepoint(session):
            await session.flush()
            await storage.put(key, data, inspection.declared_mime)
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("Ezt a fajlt mar feltoltotted ehhez a targyhoz.") from exc
    except StorageError as exc:
        forget(session, note)
        log.error("jegyzet_feltoltes_sikertelen", note_id=str(note_id), error=str(exc))
        raise DependencyUnavailableError(
            "A fajltarolo most nem elerheto, probald ujra par masodperc mulva."
        ) from exc

    log.info(
        "jegyzet_letrejott",
        note_id=str(note_id),
        course_id=str(course_id),
        size_bytes=inspection.size_bytes,
        declared_mime=inspection.declared_mime,
    )
    return note


# --------------------------------------------------------------------------- #
#  T2: a worker felveszi a munkat (lease)
# --------------------------------------------------------------------------- #
async def claim_for_processing(
    session: AsyncSession, note_id: uuid.UUID, *, now: dt.datetime | None = None
) -> Note | None:
    """A jegyzet atvetele feldolgozasra. `None`, ha mar mas dolgozik rajta.

    A `SELECT ... FOR UPDATE SKIP LOCKED` biztositja, hogy ket worker ne vegye
    fel ugyanazt a munkat.
    """
    reference = now or dt.datetime.now(dt.UTC)
    result = await session.execute(
        select(Note).where(Note.id == note_id).with_for_update(skip_locked=True)
    )
    note = result.scalar_one_or_none()
    if note is None:
        return None
    if note.processing_status in {NoteStatus.READY, NoteStatus.QUARANTINED}:
        return None
    if (
        note.processing_status is NoteStatus.PROCESSING
        and note.lease_expires_at is not None
        and note.lease_expires_at > reference
    ):
        return None

    note.processing_status = NoteStatus.PROCESSING
    note.processing_attempts += 1
    note.lease_expires_at = reference + dt.timedelta(seconds=LEASE_SECONDS)
    await session.flush()
    return note


# --------------------------------------------------------------------------- #
#  T3-T7: vegallapotok es ujraprobalkozas
# --------------------------------------------------------------------------- #
def _observe_latency(note: Note, now: dt.datetime) -> None:
    created = note.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=dt.UTC)
    note_processing_latency_seconds.observe((now - created).total_seconds())


async def mark_ready(
    session: AsyncSession,
    note: Note,
    *,
    detected_mime: str | None,
    page_count: int | None,
    extracted_text: str | None,
    preview_key: str | None,
    now: dt.datetime | None = None,
) -> Note:
    reference = now or dt.datetime.now(dt.UTC)
    note.detected_mime = detected_mime
    note.page_count = page_count
    note.extracted_text = extracted_text
    note.text_excerpt = (extracted_text or "")[:EXCERPT_CHARS] or None
    note.preview_key = preview_key
    note.processing_status = NoteStatus.READY
    note.processing_error = None
    note.processed_at = reference
    note.lease_expires_at = None
    await session.flush()
    _observe_latency(note, reference)
    return note


async def mark_partial(
    session: AsyncSession,
    note: Note,
    *,
    reason: str,
    detected_mime: str | None = None,
    page_count: int | None = None,
    extracted_text: str | None = None,
    now: dt.datetime | None = None,
) -> Note:
    """T4: a kotelezo lepesek rendben, egy opcionalis (preview) elbukott."""
    reference = now or dt.datetime.now(dt.UTC)
    if detected_mime is not None:
        note.detected_mime = detected_mime
    if page_count is not None:
        note.page_count = page_count
    if extracted_text is not None:
        note.extracted_text = extracted_text
        note.text_excerpt = extracted_text[:EXCERPT_CHARS] or None
    note.processing_status = NoteStatus.PARTIAL
    note.processing_error = reason[:500]
    note.processed_at = reference
    note.lease_expires_at = None
    await session.flush()
    _observe_latency(note, reference)
    return note


async def mark_quarantined(
    session: AsyncSession, note: Note, *, reason: str, detected_mime: str | None
) -> Note:
    """T5: a felismert tipus nem egyezik a bejelentettel."""
    note.detected_mime = detected_mime
    note.processing_status = NoteStatus.QUARANTINED
    note.processing_error = reason[:500]
    note.processed_at = dt.datetime.now(dt.UTC)
    note.lease_expires_at = None
    note.extracted_text = None
    note.text_excerpt = None
    note.preview_key = None
    await session.flush()
    log.warning("jegyzet_karantenba_kerult", note_id=str(note.id), reason=reason)
    return note


async def requeue_for_retry(session: AsyncSession, note: Note, *, reason: str) -> Note:
    """T6: atmeneti hiba, van meg probalkozas - vissza `pending` allapotba."""
    note.processing_status = NoteStatus.PENDING
    note.processing_error = reason[:500]
    note.lease_expires_at = None
    await session.flush()
    return note


async def mark_failed(session: AsyncSession, note: Note, *, reason: str) -> Note:
    """T7: elfogytak a probalkozasok, vagy nem ujraprobalhato a hiba."""
    note.processing_status = NoteStatus.FAILED
    note.processing_error = reason[:500]
    note.lease_expires_at = None
    await session.flush()
    log.warning(
        "jegyzet_feldolgozas_vegleg_hibas",
        note_id=str(note.id),
        attempts=note.processing_attempts,
        reason=reason,
    )
    return note


def should_retry(note: Note) -> bool:
    return note.processing_attempts < MAX_PROCESSING_ATTEMPTS


# --------------------------------------------------------------------------- #
#  T8: kezi vagy automatikus ujrainditas
# --------------------------------------------------------------------------- #
async def request_reprocess(session: AsyncSession, note_id: uuid.UUID) -> Note:
    note = await get_note(session, note_id)
    if note.processing_status is NoteStatus.QUARANTINED:
        raise GoneError("A karantenba kerult fajl nem dolgozhato fel ujra, csak torolheto.")
    note.processing_status = NoteStatus.PENDING
    note.processing_attempts = 0  # friss probalkozasi budzse
    note.processing_error = None
    note.lease_expires_at = None
    await session.flush()
    return note


# --------------------------------------------------------------------------- #
#  T10: lease-lejarat visszaallitasa (osszeomlas-biztonsag)
# --------------------------------------------------------------------------- #
async def reap_expired_leases(
    session: AsyncSession, *, now: dt.datetime | None = None
) -> list[Note]:
    """A kilott worker altal felvett munkak visszateteje a sorba."""
    reference = now or dt.datetime.now(dt.UTC)
    result = await session.execute(
        select(Note).where(
            Note.processing_status == NoteStatus.PROCESSING,
            Note.lease_expires_at.is_not(None),
            Note.lease_expires_at < reference,
        )
    )
    notes = list(result.scalars())
    for note in notes:
        note.processing_status = NoteStatus.PENDING
        note.lease_expires_at = None
    await session.flush()
    if notes:
        log.warning("lejart_lease_visszateve", count=len(notes))
    return notes


async def pending_notes(session: AsyncSession, *, limit: int = 100) -> list[Note]:
    """A `pending` rekordok: a sor ujraepitesenek alapja Redis-vesztes utan."""
    result = await session.execute(
        select(Note)
        .where(Note.processing_status == NoteStatus.PENDING)
        .order_by(Note.created_at)
        .limit(limit)
    )
    return list(result.scalars())


# --------------------------------------------------------------------------- #
#  T8/T9: backfill jeloltek
# --------------------------------------------------------------------------- #
async def backfill_candidates(
    session: AsyncSession, *, now: dt.datetime | None = None, limit: int = 50
) -> list[Note]:
    """Napi utanpotlas: a `failed` es a 3 napnal nem regebbi `partial` rekordok."""
    reference = now or dt.datetime.now(dt.UTC)
    cutoff = reference - dt.timedelta(days=PARTIAL_BACKFILL_DAYS)
    result = await session.execute(
        select(Note)
        .where(
            (Note.processing_status == NoteStatus.FAILED)
            | ((Note.processing_status == NoteStatus.PARTIAL) & (Note.created_at >= cutoff))
        )
        .order_by(Note.created_at)
        .limit(limit)
    )
    return list(result.scalars())


# --------------------------------------------------------------------------- #
#  Torles: a HTTP keres nem blokkol az objektumtaron
# --------------------------------------------------------------------------- #
async def delete_note(session: AsyncSession, note_id: uuid.UUID) -> None:
    note = await get_note(session, note_id)
    keys = [note.storage_key]
    if note.preview_key:
        keys.append(note.preview_key)
    for key in keys:
        session.add(PendingDeletion(storage_key=key, reason="note_deleted"))
    await session.delete(note)
    await session.flush()


async def open_deletions(session: AsyncSession, *, limit: int = 200) -> list[PendingDeletion]:
    result = await session.execute(
        select(PendingDeletion)
        .where(PendingDeletion.deleted_at.is_(None))
        .order_by(PendingDeletion.requested_at)
        .limit(limit)
    )
    return list(result.scalars())


async def note_owner_semester(session: AsyncSession, note: Note) -> Semester:
    result = await session.execute(
        select(Semester)
        .join(Course, Course.semester_id == Semester.id)
        .where(Course.id == note.course_id)
    )
    return result.scalar_one()
