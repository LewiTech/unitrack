"""A worker belepesi pontja.

Indtias:  `arq app.worker.main.WorkerSettings`

A worker ugyanabbol a kontenerkepbol indul, mint az API - csak a `command`
mas. A metrikakat sajat HTTP-kiszolgalon teszi kozze (`:9100/metrics`), igy a
Prometheus ugyanugy pullozza, mint az API-t, es a Kubernetes probe-ok is
ugyanarra a vegpontra kerdeznek.
"""

from __future__ import annotations

from typing import Any, ClassVar

from arq import cron
from prometheus_client import start_http_server

from app.config import get_settings
from app.db import dispose_engine, get_session_factory
from app.observability import REGISTRY, configure_logging, get_logger, init_metrics
from app.queue import close_pool, observe_queue_depth, redis_settings
from app.storage import get_storage
from app.worker.tasks import (
    housekeeping,
    lease_reaper,
    note_backfill,
    note_process,
    repo_rescan,
    repo_sync,
    storage_gc,
)

log = get_logger(__name__)
METRICS_PORT = 9100


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings)
    init_metrics(settings)
    ctx["settings"] = settings

    start_http_server(METRICS_PORT, registry=REGISTRY)
    get_session_factory(settings)

    storage = get_storage(settings)
    try:
        await storage.ensure_bucket()
    except Exception as exc:
        log.warning(
            "objektumtar_nem_elerheto_indulaskor",
            error=str(exc),
            kovetkezmeny="a feladatok ujraprobalkoznak, amig elerheto nem lesz",
        )

    log.info(
        "worker_elindult",
        env=settings.env,
        release=settings.release,
        metrics_port=METRICS_PORT,
        faults=sorted(settings.faults) or None,
    )


async def shutdown(ctx: dict[str, Any]) -> None:
    """Rendezett leallas: a futo feladat befejezodik, a kapcsolatok bezarulnak."""
    await close_pool()
    await dispose_engine()
    log.info("worker_leallt")


async def heartbeat(ctx: dict[str, Any]) -> None:
    """Percenkenti sorhossz-meres: ez taplalja a feldolgozasi frissesseg SLI-t."""
    await observe_queue_depth(ctx.get("settings"))


class WorkerSettings:
    """arq konfiguracio."""

    functions: ClassVar[list[Any]] = [note_process, repo_sync]
    cron_jobs: ClassVar[list[Any]] = [
        # Osszeomlas-biztonsag: 5 percenkent visszateszi a beakadt munkakat.
        cron(lease_reaper, minute=set(range(0, 60, 5)), run_at_startup=True),
        # A sorhossz metrika percenkent frissul.
        cron(heartbeat, minute=set(range(0, 60)), run_at_startup=True),
        # Kulso szinkron: 6 oranként, eltolva a csucsidotol.
        cron(repo_rescan, hour={2, 8, 14, 20}, minute=17),
        # Utanpotlas: naponta egyszer, hajnalban.
        cron(note_backfill, hour={3}, minute=23),
        # Objektumtar-szemetgyujtes: naponta.
        cron(storage_gc, hour={3}, minute=41),
        # Napi hazi feladatok: elmaradt esemenyek, naplo-megtartas.
        cron(housekeeping, hour={4}, minute=7),
    ]

    on_startup = startup
    on_shutdown = shutdown

    max_jobs = 4
    job_timeout = 120
    keep_result = 3600
    max_tries = 1  # az ujraprobalkozast mi kezeljuk, allapotgeppel es backoff-fal
    health_check_interval = 30

    # Az arq a kapcsolati beallitast attributumkent varja. A konfiguracio a
    # kornyezeti valtozokbol olvasodik be, a worker indulasakor.
    redis_settings = redis_settings()
