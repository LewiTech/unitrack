"""Az API es a web-felulet belepesi pontja.

Indtias:  `uvicorn app.main:app`

Ugyanaz a kontenerkep futtatja a workert is (`arq app.worker.main.WorkerSettings`),
csak mas `command`-dal - lasd ADR-0001.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.api import system as system_api
from app.config import get_settings
from app.db import dispose_engine, get_session_factory
from app.errors import HU_STATUS_TITLES, AuthenticationError, DomainError
from app.middleware import (
    MethodOverrideMiddleware,
    ObservabilityMiddleware,
    surface_for,
)
from app.observability import configure_logging, get_logger, init_metrics
from app.queue import close_pool
from app.storage import get_storage
from app.templating import STATIC_DIR, get_templates, is_htmx

log = get_logger(__name__)

PROBLEM_CONTENT_TYPE = "application/problem+json"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings)
    init_metrics(settings)
    get_session_factory(settings)

    try:
        await get_storage(settings).ensure_bucket()
    except Exception as exc:
        log.warning(
            "objektumtar_nem_elerheto_indulaskor",
            error=str(exc),
            kovetkezmeny="a /readyz nem keszt jelez, a feltoltes 503-at ad",
        )

    log.info(
        "alkalmazas_elindult",
        env=settings.env,
        release=settings.release,
        faults=sorted(settings.faults) or None,
    )
    try:
        yield
    finally:
        await close_pool()
        await dispose_engine()
        log.info("alkalmazas_leallt")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="UniTrack",
        description=(
            "Egyetemi tanulmanykoveto. Szemeszterek, targyak, jegyzetek, "
            "hataridok es git repok egy helyen."
        ),
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/v1/docs",
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
    )
    # A sorrend fontos: a kulso reteg a megfigyelhetoseg (minden kerest lat),
    # a belso a metodus-feluliras (a routing elott kell hatnia).
    app.add_middleware(ObservabilityMiddleware)
    app.add_middleware(MethodOverrideMiddleware)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    app.include_router(system_api.router)

    from app.api import routes_content, v1
    from app.web import routes as web_routes

    app.include_router(v1.router, prefix="/api/v1")
    # Az ICS feed a gyokerben all, nem az API alatt: a naptarprogramok
    # capability URL-t hivnak (`/calendar/{token}.ics`), nem bearer tokent.
    app.include_router(routes_content.feed_router)
    app.include_router(web_routes.router)

    _register_error_handlers(app)
    log.info("alkalmazas_osszeallt", env=settings.env, release=settings.release)
    return app


# --------------------------------------------------------------------------- #
#  Hibakezelok: ugyanaz a hiba harom alakban
# --------------------------------------------------------------------------- #
def _wants_problem_json(request: Request) -> bool:
    return surface_for(request.url.path) in {"api", "system"}


def _problem_response(request: Request, error: DomainError) -> JSONResponse:
    return JSONResponse(
        status_code=error.status,
        content=error.to_problem(instance=request.url.path),
        media_type=PROBLEM_CONTENT_TYPE,
        headers={"X-Request-Id": getattr(request.state, "request_id", "")},
    )


def _html_error(request: Request, status: int, detail: str) -> Any:
    from app.deps import csrf_token_for

    context: dict[str, Any] = {
        "request": request,
        "status_code": status,
        "title": HU_STATUS_TITLES.get(status, "Hiba tortent"),
        "detail": detail,
        "user": None,
        "nav_active": "",
        "semesters": [],
        "active_semester": None,
        "system": None,
        "app_env": get_settings().env,
        "app_release": get_settings().release,
        "csrf_token": csrf_token_for(request),
    }
    return get_templates().TemplateResponse(
        request=request, name="error.html", context=context, status_code=status
    )


def _register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: Exception) -> Any:
        error = exc if isinstance(exc, DomainError) else DomainError(str(exc))
        log.info(
            "uzleti_hiba",
            code=error.code,
            status=error.status,
            path=request.url.path,
            detail=error.detail,
        )
        if _wants_problem_json(request):
            return _problem_response(request, error)
        if isinstance(error, AuthenticationError) and not is_htmx(request):
            return RedirectResponse(url="/login", status_code=303)
        if is_htmx(request):
            # HTMX-nek HTML toredeket adunk, hogy a cel-elem helyben frissuljon.
            return get_templates().TemplateResponse(
                request=request,
                name="partials/flash.html",
                context={"request": request, "message": error.detail, "level": "error"},
                status_code=error.status,
            )
        return _html_error(request, error.status, error.detail)

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: Exception) -> Any:
        status = getattr(exc, "status_code", 500)
        detail = str(getattr(exc, "detail", "")) or HU_STATUS_TITLES.get(status, "Hiba")
        if _wants_problem_json(request):
            wrapped = DomainError(detail)
            wrapped.status = status
            wrapped.code = f"http_{status}"
            wrapped.title = HU_STATUS_TITLES.get(status, "Hiba")
            return _problem_response(request, wrapped)
        return _html_error(request, status, detail)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: Exception) -> Any:
        errors: list[dict[str, Any]] = getattr(exc, "errors", lambda: [])()
        field_errors = {
            ".".join(str(part) for part in item.get("loc", [])[1:]): item.get("msg", "")
            for item in errors
        }
        wrapped = DomainError("A megadott adatok nem ervenyesek.", field_errors=field_errors)
        wrapped.status = 422
        wrapped.code = "validation_error"
        wrapped.title = "Ervenytelen adat"
        if _wants_problem_json(request):
            return _problem_response(request, wrapped)
        return _html_error(request, 422, wrapped.detail)

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> Any:
        log.exception("kezeletlen_hiba", path=request.url.path, error_class=type(exc).__name__)
        wrapped = DomainError("Varatlan hiba tortent. A hibat naploztuk.")
        wrapped.status = 500
        wrapped.code = "internal_error"
        wrapped.title = HU_STATUS_TITLES[500]
        if _wants_problem_json(request):
            return _problem_response(request, wrapped)
        return _html_error(request, 500, wrapped.detail)


app = create_app()
