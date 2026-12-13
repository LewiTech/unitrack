"""Strukturalt naplozas es Prometheus-metrikak.

A naplo es a metrika ugyanazt a ket kerdest szolgalja ki:
  * mi tortent egy konkret keressel (naplo, `request_id` korrelacioval),
  * hogyan viselkedik a rendszer osszessegeben (metrika, SLI-k alapja).

A metrikanevek `unitrack_` prefixet kapnak, a HTTP-metrika neve szandekosan a
Prometheus konvenciot koveti, hogy a kesz dashboard-sablonok is mukodjenek.
"""

from __future__ import annotations

import logging
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

import structlog
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, Info

from app.config import Settings

# --------------------------------------------------------------------------- #
#  Kereskoveto azonosito
# --------------------------------------------------------------------------- #
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


def new_request_id() -> str:
    return uuid.uuid4().hex[:16]


@contextmanager
def request_context(request_id: str | None = None) -> Iterator[str]:
    """A naplobejegyzesek `request_id`-jat allitja be a blokk idejere."""
    rid = request_id or new_request_id()
    token = request_id_var.set(rid)
    try:
        yield rid
    finally:
        request_id_var.reset(token)


def _add_request_id(
    _logger: Any, _name: str, event_dict: structlog.types.EventDict
) -> structlog.types.EventDict:
    rid = request_id_var.get()
    if rid is not None:
        event_dict["request_id"] = rid
    return event_dict


def configure_logging(settings: Settings) -> None:
    """Naplozas beallitasa: JSON a kontenerben, szines szoveg fejlesztes alatt."""
    shared: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        _add_request_id,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.UnicodeDecoder(),
    ]
    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer()
        if settings.log_format == "json"
        else structlog.dev.ConsoleRenderer(colors=True)
    )

    structlog.configure(
        processors=[
            *shared,
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping()[settings.log_level]
        ),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )

    # A kulso konyvtarak (uvicorn, sqlalchemy) naplojat ugyanebbe a formaba
    # vezetjuk, hogy a Loki-ban egyetlen semaval lehessen kerdezni.
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=logging.getLevelNamesMapping()[settings.log_level],
        force=True,
    )
    for noisy in ("uvicorn.access", "uvicorn.error", "sqlalchemy.engine"):
        logging.getLogger(noisy).handlers = []
        logging.getLogger(noisy).propagate = True


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)  # type: ignore[no-any-return]


# --------------------------------------------------------------------------- #
#  Metrikak
# --------------------------------------------------------------------------- #
#  Sajat registry: igy a tesztekben uj registry hozhato letre, es nem
#  utkoznek a duplikalt metrikanevek.
REGISTRY = CollectorRegistry(auto_describe=True)

build_info = Info(
    "unitrack_build",
    "Az eppen futo valtozat azonositoi",
    registry=REGISTRY,
)

# --- szinkron (HTTP) utvonal ------------------------------------------------
http_requests_total = Counter(
    "unitrack_http_requests_total",
    "HTTP keresek szama",
    labelnames=("method", "route", "status_class", "surface"),
    registry=REGISTRY,
)
http_request_duration_seconds = Histogram(
    "unitrack_http_request_duration_seconds",
    "HTTP keresek kiszolgalasi ideje masodpercben",
    labelnames=("method", "route", "surface"),
    # A 0.2 s az SLO-kuszob: szandekosan hatarpont, hogy a kvantilis
    # szamitas ne interpolacioval alljon elo.
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.5, 1.0, 2.5, 5.0, 10.0),
    registry=REGISTRY,
)
http_requests_in_flight = Gauge(
    "unitrack_http_requests_in_flight",
    "Eppen feldolgozas alatt levo HTTP keresek",
    registry=REGISTRY,
)

# --- aszinkron (worker) utvonal --------------------------------------------
jobs_total = Counter(
    "unitrack_jobs_total",
    "Lefutott hatterfeladatok szama kimenet szerint",
    labelnames=("job", "outcome"),
    registry=REGISTRY,
)
job_duration_seconds = Histogram(
    "unitrack_job_duration_seconds",
    "Hatterfeladatok futasi ideje masodpercben",
    labelnames=("job",),
    buckets=(0.05, 0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0),
    registry=REGISTRY,
)
job_retries_total = Counter(
    "unitrack_job_retries_total",
    "Hatterfeladatok ujraprobalkozasai",
    labelnames=("job",),
    registry=REGISTRY,
)
note_processing_latency_seconds = Histogram(
    "unitrack_note_processing_latency_seconds",
    "Feltoltestol a 'ready' allapotig eltelt ido masodpercben",
    buckets=(1.0, 2.5, 5.0, 10.0, 20.0, 30.0, 60.0, 120.0, 300.0),
    registry=REGISTRY,
)
queue_depth = Gauge(
    "unitrack_queue_depth",
    "A feladatsorban varakozo elemek szama",
    labelnames=("queue",),
    registry=REGISTRY,
)
pending_items = Gauge(
    "unitrack_pending_items",
    "Feldolgozasra varo vagy hibas rekordok szama allapot szerint",
    labelnames=("kind", "status"),
    registry=REGISTRY,
)

# --- kulso integracio -------------------------------------------------------
external_requests_total = Counter(
    "unitrack_external_requests_total",
    "Kulso API hivasok szama kimenet szerint",
    labelnames=("service", "outcome"),
    registry=REGISTRY,
)
external_request_duration_seconds = Histogram(
    "unitrack_external_request_duration_seconds",
    "Kulso API hivasok valaszideje masodpercben",
    labelnames=("service",),
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
    registry=REGISTRY,
)
external_rate_limit_remaining = Gauge(
    "unitrack_external_rate_limit_remaining",
    "A kulso API altal jelzett maradek keresszam",
    labelnames=("service",),
    registry=REGISTRY,
)
fault_injection_active = Gauge(
    "unitrack_fault_injection_active",
    "1, ha hibainjektalasi kapcsolo aktiv (eles kornyezetben mindig 0 kell legyen)",
    labelnames=("fault",),
    registry=REGISTRY,
)
degraded_mode = Gauge(
    "unitrack_degraded_mode",
    "1, ha egy kulso integracio degradalt allapotban van",
    labelnames=("service",),
    registry=REGISTRY,
)


def status_class(status_code: int) -> str:
    """A HTTP statuszkod osztalya (2xx, 4xx, 5xx) - az SLI ezen alapul."""
    return f"{status_code // 100}xx"


def init_metrics(settings: Settings) -> None:
    """Allando cimkek beallitasa es a nullara inicializalt sorozatok letrehozasa."""
    build_info.info(
        {
            "version": settings.release,
            "environment": settings.env,
            "service": settings.service_name,
        }
    )
    # Elozetesen letrehozott sorozatok: igy a dashboard nem "no data"-t mutat,
    # amig az elso esemeny be nem kovetkezik.
    for service in ("github",):
        degraded_mode.labels(service=service).set(0)
        external_rate_limit_remaining.labels(service=service).set(-1)
    queue_depth.labels(queue="default").set(0)

    # A hibainjektalas allapota metrikaban is megjelenik: igy a riasztas
    # ellenorizheto, es eles kornyezetben kiderul a konfiguracios hiba.
    known_faults = (
        "github_500",
        "github_rate_limit",
        "github_timeout",
        "storage_down",
        "note_preview_fail",
        "note_extract_fail",
    )
    active = settings.faults
    for fault in known_faults:
        fault_injection_active.labels(fault=fault).set(1 if fault in active else 0)
