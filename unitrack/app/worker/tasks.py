"""Hatterfeladatok.

Ket munkafajta van:

* **esemenyvezerelt**: `note_process` (feltoltes utan), `repo_sync` (linkeles
  vagy kezi frissites utan);
* **utemezett helyreallito**: lease-visszaallitas, backfill, elavulas-jelzes,
  objektumtar-szemetgyujtes, naplo-megtartas.

Az utemezett feladatok teszik a rendszert ongyogyitova: egy kilott worker, egy
ures Redis vagy egy atmeneti objektumtar-kieses utan emberi beavatkozas nelkul
all helyre az allapot. Ez a megbizhatosagi bizonyitek alapja.
"""

from __future__ import annotations

import datetime as dt
import random
import time
import uuid
from typing import Any

from app.config import Settings, get_settings
from app.db import get_session_factory
from app.errors import GoneError
from app.models import JobRun, JobStatus, NoteStatus, PendingDeletion
from app.observability import (
    get_logger,
    job_duration_seconds,
    job_retries_total,
    jobs_total,
    request_context,
)
from app.queue import enqueue_note_process, enqueue_repo_sync, observe_queue_depth
from app.services import events as events_service
from app.services import jobs as jobs_service
from app.services import notes as notes_service
from app.services import processing
from app.services import repos as repos_service
from app.services.github import (
    GitHubClient,
    GitHubNotFound,
    GitHubNotModified,
    GitHubRateLimited,
)
from app.services.notes import preview_key_for, quarantine_key_for
from app.storage import StorageError, get_storage

log = get_logger(__name__)

JOB_NOTE_PROCESS = "note.process"
JOB_REPO_SYNC = "repo.sync"
JOB_NOTE_BACKFILL = "note.backfill"
JOB_REPO_RESCAN = "repo.rescan"
JOB_LEASE_REAPER = "lease.reaper"
JOB_STORAGE_GC = "storage.gc"
JOB_HOUSEKEEPING = "housekeeping"


def _jitter(seconds: int, ratio: float = 0.2) -> int:
    """+/-20% szorás, hogy az ujraprobalkozasok ne egyszerre erkezzenek."""
    spread = int(seconds * ratio)
    return max(1, seconds + random.randint(-spread, spread))


def _settings(ctx: dict[str, Any]) -> Settings:
    value = ctx.get("settings")
    return value if isinstance(value, Settings) else get_settings()


# --------------------------------------------------------------------------- #
#  note.process - a fo feldolgozo feladat
# --------------------------------------------------------------------------- #
async def note_process(ctx: dict[str, Any], note_id_raw: str) -> str:
    """Egy jegyzet feldolgozasa. A visszateresi ertek a vegso allapot neve."""
    settings = _settings(ctx)
    note_id = uuid.UUID(note_id_raw)
    storage = get_storage(settings)
    factory = get_session_factory(settings)
    started = time.perf_counter()
    correlation_id = str(ctx.get("job_id") or "")

    with request_context(correlation_id or None):
        async with factory() as session:
            note = await notes_service.claim_for_processing(session, note_id)
            if note is None:
                await session.commit()
                jobs_total.labels(job=JOB_NOTE_PROCESS, outcome="skipped").inc()
                log.info("jegyzet_feldolgozas_kihagyva", note_id=note_id_raw)
                return "skipped"

            run = await jobs_service.start_run(
                session,
                job_type=JOB_NOTE_PROCESS,
                entity_type="note",
                entity_id=note_id,
                attempt=note.processing_attempts,
                correlation_id=correlation_id or None,
            )
            attempt = note.processing_attempts
            declared_mime = note.declared_mime
            storage_key = note.storage_key
            title = note.title
            course_id = note.course_id
            await session.commit()

        outcome = "failed"
        data: bytes | None = None
        error_class: str | None = None
        error_message: str | None = None
        try:
            try:
                if settings.fault_active("storage_down"):
                    raise StorageError("Injektalt objektumtar-kieses.")
                data = await storage.get(storage_key)
            except StorageError as exc:
                raise processing.wrap_storage_error(exc) from exc

            result = processing.process_note_bytes(
                data, declared_mime=declared_mime, title=title, settings=settings
            )

            preview_key: str | None = None
            if result.preview is not None:
                preview_key = preview_key_for(course_id, note_id)
                try:
                    await storage.put(preview_key, result.preview, "image/webp")
                except StorageError as exc:
                    # A preview feltoltese opcionalis lepes -> reszben feldolgozott.
                    result.warnings.append("Az elonezet mentese nem sikerult.")
                    preview_key = None
                    log.info("elonezet_mentes_sikertelen", error=str(exc))

            async with factory() as session:
                fresh = await notes_service.get_note(session, note_id)
                if result.warnings:
                    await notes_service.mark_partial(
                        session,
                        fresh,
                        reason=" ".join(result.warnings)[:500],
                        detected_mime=result.detected_mime,
                        page_count=result.page_count,
                        extracted_text=result.extracted_text,
                    )
                    if preview_key:
                        fresh.preview_key = preview_key
                    outcome = NoteStatus.PARTIAL.value
                else:
                    await notes_service.mark_ready(
                        session,
                        fresh,
                        detected_mime=result.detected_mime,
                        page_count=result.page_count,
                        extracted_text=result.extracted_text,
                        preview_key=preview_key,
                    )
                    outcome = NoteStatus.READY.value
                await _close_run(session, run.id, JobStatus.SUCCEEDED)
                await session.commit()

            log.info(
                "jegyzet_feldolgozva",
                note_id=note_id_raw,
                allapot=outcome,
                attempt=attempt,
                page_count=result.page_count,
                szoveg_hossz=len(result.extracted_text or ""),
            )
            return outcome

        except processing.QuarantineRequired as exc:
            outcome = NoteStatus.QUARANTINED.value
            error_class, error_message = exc.error_class, str(exc)
            async with factory() as session:
                fresh = await notes_service.get_note(session, note_id)
                await notes_service.mark_quarantined(
                    session,
                    fresh,
                    reason=exc.user_message,
                    detected_mime=exc.detected_mime,
                )
                session.add(PendingDeletion(storage_key=storage_key, reason="quarantined"))
                await _close_run(session, run.id, JobStatus.SUCCEEDED, error_class, error_message)
                await session.commit()
            # A fajl masolata a karanten prefix ala kerul, hogy vizsgalhato legyen.
            if data is not None:
                try:
                    await storage.put(
                        quarantine_key_for(note_id, ""), data, "application/octet-stream"
                    )
                except StorageError:
                    log.info("karanten_masolat_kimaradt", note_id=note_id_raw)
            return outcome

        except processing.TransientFailure as exc:
            error_class, error_message = exc.error_class, str(exc)
            async with factory() as session:
                fresh = await notes_service.get_note(session, note_id)
                if notes_service.should_retry(fresh):
                    delay = _jitter(jobs_service.backoff_seconds(attempt))
                    await notes_service.requeue_for_retry(session, fresh, reason=exc.user_message)
                    await _close_run(session, run.id, JobStatus.FAILED, error_class, error_message)
                    await session.commit()
                    job_retries_total.labels(job=JOB_NOTE_PROCESS).inc()
                    await enqueue_note_process(note_id, defer_seconds=delay)
                    log.warning(
                        "jegyzet_feldolgozas_ujraprobalas",
                        note_id=note_id_raw,
                        attempt=attempt,
                        kovetkezo_probalkozas_sec=delay,
                        error=str(exc),
                    )
                    outcome = "retry"
                    return outcome
                await notes_service.mark_failed(session, fresh, reason=exc.user_message)
                await _close_run(session, run.id, JobStatus.FAILED, error_class, error_message)
                await session.commit()
            outcome = NoteStatus.FAILED.value
            return outcome

        except processing.ProcessingFailure as exc:
            error_class, error_message = exc.error_class, str(exc)
            async with factory() as session:
                fresh = await notes_service.get_note(session, note_id)
                await notes_service.mark_failed(session, fresh, reason=exc.user_message)
                await _close_run(session, run.id, JobStatus.FAILED, error_class, error_message)
                await session.commit()
            outcome = NoteStatus.FAILED.value
            return outcome

        finally:
            jobs_total.labels(job=JOB_NOTE_PROCESS, outcome=outcome).inc()
            job_duration_seconds.labels(job=JOB_NOTE_PROCESS).observe(time.perf_counter() - started)


async def _close_run(
    session: Any,
    run_id: uuid.UUID,
    status: JobStatus,
    error_class: str | None = None,
    error_message: str | None = None,
) -> None:
    run = await session.get(JobRun, run_id)
    if run is not None:
        await jobs_service.finish_run(
            session,
            run,
            status=status,
            error_class=error_class,
            error_message=error_message,
        )


# --------------------------------------------------------------------------- #
#  repo.sync - a kulso integracio
# --------------------------------------------------------------------------- #
async def repo_sync(ctx: dict[str, Any], repo_id_raw: str, manual: bool = False) -> str:
    settings = _settings(ctx)
    repo_id = uuid.UUID(repo_id_raw)
    factory = get_session_factory(settings)
    started = time.perf_counter()
    outcome = "error"

    async with factory() as session:
        repo = await repos_service.claim_for_sync(session, repo_id, manual=manual)
        if repo is None:
            await session.commit()
            jobs_total.labels(job=JOB_REPO_SYNC, outcome="skipped").inc()
            return "skipped"
        run = await jobs_service.start_run(
            session,
            job_type=JOB_REPO_SYNC,
            entity_type="repo_link",
            entity_id=repo_id,
            attempt=repo.sync_attempts,
        )
        ref = repos_service.repo_ref(repo)
        etag = repo.http_etag
        run_id = run.id
        await session.commit()

    try:
        async with GitHubClient(settings) as client:
            snapshot = await client.fetch_snapshot(ref, etag=etag)
        async with factory() as session:
            fresh = await repos_service.get_repo_link(session, repo_id)
            await repos_service.apply_success(session, fresh, snapshot)
            await _close_run(session, run_id, JobStatus.SUCCEEDED)
            await session.commit()
        outcome = "ok"
        log.info("repo_szinkron_kesz", repo=ref.slug, commit=snapshot.last_commit_sha)

    except GitHubNotModified:
        async with factory() as session:
            fresh = await repos_service.get_repo_link(session, repo_id)
            await repos_service.apply_success(session, fresh, None)
            await _close_run(session, run_id, JobStatus.SKIPPED, "NotModified")
            await session.commit()
        outcome = "not_modified"

    except GitHubRateLimited as exc:
        async with factory() as session:
            fresh = await repos_service.get_repo_link(session, repo_id)
            await repos_service.apply_rate_limited(session, fresh, reset_at=exc.reset_at)
            await _close_run(session, run_id, JobStatus.FAILED, "GithubRateLimited", str(exc))
            await session.commit()
        outcome = "rate_limited"

    except GitHubNotFound as exc:
        async with factory() as session:
            fresh = await repos_service.get_repo_link(session, repo_id)
            await repos_service.apply_not_found(session, fresh)
            await _close_run(session, run_id, JobStatus.FAILED, "GithubNotFound", str(exc))
            await session.commit()
        outcome = "not_found"

    except Exception as exc:
        error_code = getattr(exc, "code", "unexpected")
        async with factory() as session:
            fresh = await repos_service.get_repo_link(session, repo_id)
            await repos_service.apply_error(session, fresh, error_code=str(error_code))
            await _close_run(session, run_id, JobStatus.FAILED, type(exc).__name__, str(exc))
            await session.commit()
        outcome = "error"

    finally:
        jobs_total.labels(job=JOB_REPO_SYNC, outcome=outcome).inc()
        job_duration_seconds.labels(job=JOB_REPO_SYNC).observe(time.perf_counter() - started)
    return outcome


# --------------------------------------------------------------------------- #
#  Utemezett helyreallito feladatok
# --------------------------------------------------------------------------- #
async def lease_reaper(ctx: dict[str, Any]) -> int:
    """T10/R9: a kilott worker altal felvett munkak visszateteje a sorba.

    Ez teszi a rendszert osszeomlas-biztossa: ha egy pod futas kozben all le,
    a munkaja legfeljebb a lease idotartamaig all, utana automatikusan folytatodik.
    """
    settings = _settings(ctx)
    factory = get_session_factory(settings)
    requeued = 0
    async with factory() as session:
        for note in await notes_service.reap_expired_leases(session):
            await enqueue_note_process(note.id)
            requeued += 1
        for repo in await repos_service.reap_stuck_syncs(session):
            await enqueue_repo_sync(repo.id)
            requeued += 1
        # Redis-vesztes utan: a `pending` rekordok ujra sorba allitasa.
        for note in await notes_service.pending_notes(session, limit=50):
            await enqueue_note_process(note.id)
            requeued += 1
        await session.commit()
    await observe_queue_depth(settings)
    if requeued:
        log.info("lease_reaper_lefutott", requeued=requeued)
    jobs_total.labels(job=JOB_LEASE_REAPER, outcome="succeeded").inc()
    return requeued


async def note_backfill(ctx: dict[str, Any]) -> int:
    """T8/T9: a hibas es reszben feldolgozott jegyzetek utanpotlasa."""
    settings = _settings(ctx)
    factory = get_session_factory(settings)
    count = 0
    async with factory() as session:
        for note in await notes_service.backfill_candidates(session):
            try:
                await notes_service.request_reprocess(session, note.id)
            except GoneError:
                continue
            await enqueue_note_process(note.id, defer_seconds=_jitter(5))
            count += 1
        await session.commit()
    log.info("backfill_lefutott", jeloltek=count)
    jobs_total.labels(job=JOB_NOTE_BACKFILL, outcome="succeeded").inc()
    return count


async def repo_rescan(ctx: dict[str, Any]) -> int:
    """R7/R8: elavulas jelzese es az idoszeru szinkronok sorba allitasa."""
    settings = _settings(ctx)
    factory = get_session_factory(settings)
    count = 0
    async with factory() as session:
        await repos_service.mark_stale(session)
        for repo in await repos_service.due_for_sync(session):
            await enqueue_repo_sync(repo.id)
            count += 1
        await repos_service.count_degraded(session)
        await session.commit()
    jobs_total.labels(job=JOB_REPO_RESCAN, outcome="succeeded").inc()
    return count


async def storage_gc(ctx: dict[str, Any]) -> int:
    """Az objektumtar es az adatbazis konzisztenciaja.

    Az igazsag forrasa **mindig** az adatbazis: amire nincs DB-hivatkozas, az
    torolheto. A torlesi szandek a `pending_deletion` tablaban van, igy egy
    objektumtar-kieses nem akadalyozza a torlest a feluleten.
    """
    settings = _settings(ctx)
    factory = get_session_factory(settings)
    storage = get_storage(settings)
    removed = 0
    async with factory() as session:
        for item in await notes_service.open_deletions(session):
            try:
                await storage.delete_prefix(item.storage_key)
            except StorageError as exc:
                log.info("torles_kesobb", key=item.storage_key, error=str(exc))
                continue
            item.deleted_at = dt.datetime.now(dt.UTC)
            removed += 1
        await session.commit()
    if removed:
        log.info("objektum_torles_lefutott", removed=removed)
    jobs_total.labels(job=JOB_STORAGE_GC, outcome="succeeded").inc()
    return removed


async def housekeeping(ctx: dict[str, Any]) -> dict[str, int]:
    """Napi hazi feladatok: elmaradt esemenyek, naplo-megtartas, metrikak."""
    settings = _settings(ctx)
    factory = get_session_factory(settings)
    async with factory() as session:
        missed = await events_service.mark_missed(session)
        pruned = await jobs_service.prune(session)
        await notes_service.counts_by_status(session)
        await repos_service.count_degraded(session)
        await session.commit()
    jobs_total.labels(job=JOB_HOUSEKEEPING, outcome="succeeded").inc()
    log.info("hazi_feladat_lefutott", elmaradt_esemenyek=missed, torolt_naplo=pruned)
    return {"missed_events": missed, "pruned_job_runs": pruned}
