"""A worker futasnaploja (`job_run`) es a hozza tartozo statisztikak.

A naplo nem diagnosztikai luxus: ez tamasztja ala a hiba- es helyreallitasi
utvonalat. A `docs/evidence/` bizonyitekok ebbol a tablabol szarmaznak.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence
from typing import Any, cast

from sqlalchemy import delete, func, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import JobRun, JobStatus

SUCCESS_RETENTION_DAYS = 30
FAILURE_RETENTION_DAYS = 180


async def start_run(
    session: AsyncSession,
    *,
    job_type: str,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    attempt: int = 1,
    correlation_id: str | None = None,
) -> JobRun:
    run = JobRun(
        job_type=job_type,
        entity_type=entity_type,
        entity_id=entity_id,
        attempt=attempt,
        status=JobStatus.RUNNING,
        correlation_id=correlation_id,
    )
    session.add(run)
    await session.flush()
    return run


async def finish_run(
    session: AsyncSession,
    run: JobRun,
    *,
    status: JobStatus,
    error_class: str | None = None,
    error_message: str | None = None,
) -> JobRun:
    now = dt.datetime.now(dt.UTC)
    started = run.started_at
    if started.tzinfo is None:
        started = started.replace(tzinfo=dt.UTC)
    run.finished_at = now
    run.duration_ms = int((now - started).total_seconds() * 1000)
    run.status = status
    run.error_class = error_class
    run.error_message = (error_message or None) and error_message[:1000]
    await session.flush()
    return run


async def recent_runs(
    session: AsyncSession, *, limit: int = 100, job_type: str | None = None
) -> list[JobRun]:
    stmt = select(JobRun).order_by(JobRun.started_at.desc()).limit(limit)
    if job_type:
        stmt = stmt.where(JobRun.job_type == job_type)
    return list((await session.execute(stmt)).scalars())


async def runs_for_entity(
    session: AsyncSession, entity_type: str, entity_id: uuid.UUID, *, limit: int = 20
) -> list[JobRun]:
    result = await session.execute(
        select(JobRun)
        .where(JobRun.entity_type == entity_type, JobRun.entity_id == entity_id)
        .order_by(JobRun.started_at.desc())
        .limit(limit)
    )
    return list(result.scalars())


async def status_counts(session: AsyncSession, *, hours: int = 24) -> dict[str, int]:
    since = dt.datetime.now(dt.UTC) - dt.timedelta(hours=hours)
    result = await session.execute(
        select(JobRun.status, func.count(JobRun.id))
        .where(JobRun.started_at >= since)
        .group_by(JobRun.status)
    )
    counts = {status.value: 0 for status in JobStatus}
    for status, count in result.all():
        counts[status.value if hasattr(status, "value") else str(status)] = int(count)
    return counts


async def prune(session: AsyncSession, now: dt.datetime | None = None) -> int:
    """Megtartasi szabaly: a naplo nem nohet korlatlanul."""
    reference = now or dt.datetime.now(dt.UTC)
    removed = 0
    for statuses, days in (
        ((JobStatus.SUCCEEDED, JobStatus.SKIPPED), SUCCESS_RETENTION_DAYS),
        ((JobStatus.FAILED,), FAILURE_RETENTION_DAYS),
    ):
        result = await session.execute(
            delete(JobRun).where(
                JobRun.status.in_(statuses),
                JobRun.started_at < reference - dt.timedelta(days=days),
            )
        )
        removed += cast("CursorResult[Any]", result).rowcount or 0
    await session.flush()
    return int(removed)


def backoff_seconds(attempt: int, base: int = 10, cap: int = 2700) -> int:
    """Exponencialis varakozas: 10 s, 40 s, 160 s, ... felso korlattal.

    Jitter nelkuli, determinisztikus valtozat - igy a tesztek ellenorizhetok.
    A tenyleges jittert a hivo adja hozza (`app/worker/tasks.py`).
    """
    # A `pow` visszateresi tipusa negativ kitevonel float lehet, ezert a
    # kitevot elore korlatozzuk es a vegeredmenyt explicit egeszre hozzuk.
    exponent = max(attempt, 1) - 1
    delay: int = min(base * 4**exponent, cap)
    return delay


def retry_schedule(max_attempts: int) -> Sequence[int]:
    return [backoff_seconds(attempt) for attempt in range(1, max_attempts + 1)]
