"""Redis feladatsor (arq).

Az API csak sorba allit, a worker dolgozik. Az `enqueue` szandekosan nem dob
kivetelt, ha a Redis nem elerheto: a felhasznaloi muvelet nem bukhat el azon,
hogy a sor eppen nem irhato - a rekord `pending` allapotban marad, es a reaper
feladat kesobb ujra sorba allitja. Ez a tervezett degradalt mukodes.
"""

from __future__ import annotations

import uuid
from typing import Any

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.config import Settings, get_settings
from app.observability import get_logger, queue_depth

log = get_logger(__name__)

JOB_NOTE_PROCESS = "note_process"
JOB_REPO_SYNC = "repo_sync"

_pool: ArqRedis | None = None


def redis_settings(settings: Settings | None = None) -> RedisSettings:
    cfg = settings or get_settings()
    return RedisSettings.from_dsn(cfg.redis_url)


async def get_pool(settings: Settings | None = None) -> ArqRedis:
    global _pool
    if _pool is None:
        _pool = await create_pool(redis_settings(settings))
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.aclose()
    _pool = None


async def enqueue(
    job: str,
    *args: Any,
    defer_seconds: int | None = None,
    settings: Settings | None = None,
) -> bool:
    """Feladat sorba allitasa. `False`, ha a sor nem elerheto."""
    try:
        pool = await get_pool(settings)
        kwargs: dict[str, Any] = {}
        if defer_seconds:
            kwargs["_defer_by"] = defer_seconds
        await pool.enqueue_job(job, *args, **kwargs)
        return True
    except Exception as exc:
        log.warning(
            "sorba_allitas_sikertelen",
            job=job,
            error=str(exc),
            error_class=type(exc).__name__,
            kovetkezmeny="a rekord pending allapotban marad, a reaper ujraprobalja",
        )
        return False


async def enqueue_note_process(note_id: uuid.UUID, defer_seconds: int | None = None) -> bool:
    return await enqueue(JOB_NOTE_PROCESS, str(note_id), defer_seconds=defer_seconds)


async def enqueue_repo_sync(
    repo_id: uuid.UUID, *, manual: bool = False, defer_seconds: int | None = None
) -> bool:
    """Repo szinkron sorba allitasa.

    `manual=True` eseten a feladat megkeruli az utemezesi korlatot
    (`next_sync_after`): a felhasznalo "Frissites" gombja mindig hasson,
    fuggetlenul attol, mikor futott az utolso automatikus szinkron.
    """
    return await enqueue(JOB_REPO_SYNC, str(repo_id), manual, defer_seconds=defer_seconds)


async def observe_queue_depth(settings: Settings | None = None) -> int:
    """A sor hossza metrikaba - erre epul a feldolgozasi frissesseg SLI."""
    try:
        pool = await get_pool(settings)
        depth = await pool.zcard("arq:queue")
    except Exception:
        return -1
    queue_depth.labels(queue="default").set(depth)
    return int(depth)
