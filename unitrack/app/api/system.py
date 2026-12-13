"""Rendszervegpontok: egeszseg, keszenlet, verzio, metrikak, SLO.

Harom szintu allapotellenorzes, mert a Kubernetes haromfele kerdest tesz fel:

* `/healthz`  - **el-e** a folyamat? Fuggosegeket nem ellenoriz, kulonben egy
  adatbazis-kieses a podok ujrainditasi hurkat valtana ki.
* `/readyz`   - **ki tud-e szolgalni**? Ellenorzi az adatbazist (kotelezo) es az
  objektumtarat (`strict` modban kotelezo, `core` modban csak jelzes).
* `/startupz` - **elkeszult-e az indulas**? Lassu indulasnal ez vedi a
  liveness probe-ot a korai ujrainditastol.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.config import Settings, get_settings
from app.db import check_database
from app.observability import REGISTRY, get_logger
from app.queue import observe_queue_depth
from app.storage import get_storage

log = get_logger(__name__)
router = APIRouter(tags=["rendszer"])

SettingsDep = Annotated[Settings, Depends(get_settings)]


@router.get("/healthz", summary="Eletjel (liveness)")
async def healthz(settings: SettingsDep) -> dict[str, str]:
    return {"status": "ok", "service": settings.service_name, "release": settings.release}


@router.get("/startupz", summary="Indulas kesz (startup)")
async def startupz(settings: SettingsDep) -> dict[str, Any]:
    database_ok = await _safe(check_database)
    return {
        "status": "ok" if database_ok else "starting",
        "checks": {"database": database_ok},
    }


@router.get("/readyz", summary="Keszenlet (readiness)")
async def readyz(
    response: Response,
    settings: SettingsDep,
    mode: Annotated[Literal["strict", "core"], Query()] = "strict",
) -> dict[str, Any]:
    """Ketszintu keszenlet.

    `core` modban egy hosszabb objektumtar-kieses alatt az alkalmazas olvashato
    marad (a jegyzetek listaja es a hataridok mukodnek, csak a feltoltes nem) -
    ez tervezett degradacio, nem rejtett hiba.
    """
    database_ok = await _safe(check_database)
    storage_ok = await _safe(get_storage(settings).healthy)
    queue_depth = await observe_queue_depth(settings)

    checks = {
        "database": database_ok,
        "object_storage": storage_ok,
        "queue_reachable": queue_depth >= 0,
    }
    ready = database_ok if mode == "core" else database_ok and storage_ok
    if not ready:
        response.status_code = 503

    payload: dict[str, Any] = {
        "status": "ready" if ready else "not_ready",
        "mode": mode,
        "checks": checks,
        "degraded": [name for name, value in checks.items() if not value],
    }
    if settings.faults:
        # Figyelmeztetes: hibainjektalas aktiv. Prodban ez sosem lehet igy.
        payload["fault_injection"] = sorted(settings.faults)
        log.warning("hibainjektalas_aktiv", faults=sorted(settings.faults))
    return payload


@router.get("/version", summary="Valtozat es kornyezet")
async def version(settings: SettingsDep) -> dict[str, str]:
    return {
        "service": settings.service_name,
        "release": settings.release,
        "environment": settings.env,
    }


@router.get("/metrics", summary="Prometheus metrikak", include_in_schema=False)
async def metrics(settings: SettingsDep) -> Response:
    await observe_queue_depth(settings)
    return Response(content=generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)


@router.get("/slo", summary="Az SLO celok gepi olvashato leirasa")
async def slo(settings: SettingsDep) -> dict[str, Any]:
    """Az SLO celok a kodban vannak, nem csak a dokumentacioban.

    Igy a dashboard es a riasztasi szabalyok ugyanabbol a forrasbol
    szarmaznak, es nem tudnak szetcsuszni a leirastol.
    """
    return {
        "slos": [
            {
                "name": "availability",
                "description": "A nem-5xx valaszok aranya a felhasznaloi utvonalakon",
                "target": 0.99,
                "window_days": 30,
            },
            {
                "name": "latency",
                "description": (
                    f"A {settings.slo_latency_target_ms} ms alatt kiszolgalt keresek aranya"
                ),
                "target": 0.95,
                "window_days": 30,
                "threshold_ms": settings.slo_latency_target_ms,
            },
            {
                "name": "processing_freshness",
                "description": (
                    f"A {settings.note_processing_target_seconds} masodpercen belul "
                    "feldolgozott jegyzetek aranya"
                ),
                "target": 0.95,
                "window_days": 7,
                "threshold_seconds": settings.note_processing_target_seconds,
            },
        ]
    }


async def _safe(check: Any) -> bool:
    try:
        return bool(await check())
    except Exception as exc:
        log.warning(
            "keszenleg_ellenorzes_hiba", check=getattr(check, "__name__", "?"), error=str(exc)
        )
        return False
