"""Kozbeekelt retegek: kereskoveto azonosito, naplozas es metrikak.

Egy keres harom nyomot hagy, mindharom ugyanazzal a `request_id`-val:
  * HTTP valaszfejlec (`X-Request-Id`) - a felhasznalo/hibajegy ezt tudja idezni,
  * strukturalt naplobejegyzes - Lokiban kereshetoen,
  * metrika (azonosito nelkul, csak cimkekkel) - Prometheusban aggregalva.

Igy egy incidens vizsgalata a dashboardrol (metrika) egyetlen naploig
(request_id) vezet, kezi korrelacio nelkul.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp

from app.observability import (
    get_logger,
    http_request_duration_seconds,
    http_requests_in_flight,
    http_requests_total,
    new_request_id,
    request_context,
    status_class,
)

log = get_logger("http")

REQUEST_ID_HEADER = "X-Request-Id"
SYSTEM_PATHS = frozenset({"/healthz", "/readyz", "/startupz", "/metrics", "/version", "/slo"})


def surface_for(path: str) -> str:
    """A keres "felszine": az SLI csak a felhasznaloi utvonalakra vonatkozik."""
    if path in SYSTEM_PATHS:
        return "system"
    if path.startswith("/api/"):
        return "api"
    if path.startswith("/static/"):
        return "static"
    if path.startswith("/calendar/"):
        return "feed"
    return "web"


def route_template(request: Request) -> str:
    """A route sablonja (`/courses/{course_id}`), nem a konkret URL.

    Enelkul a metrika kardinalitasa az azonositok szamaval nonne.
    """
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if isinstance(path, str):
        return path
    return "__unmatched__"


class ObservabilityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get(REQUEST_ID_HEADER)
        path = request.url.path
        surface = surface_for(path)
        started = time.perf_counter()

        with request_context(incoming or new_request_id()) as request_id:
            request.state.request_id = request_id
            http_requests_in_flight.inc()
            try:
                response = await call_next(request)
            except Exception:
                duration = time.perf_counter() - started
                self._record(request, "500", surface, duration)
                log.exception(
                    "keres_kivetellel_vegzodott",
                    method=request.method,
                    path=path,
                    duration_ms=round(duration * 1000, 2),
                )
                raise
            finally:
                http_requests_in_flight.dec()

            duration = time.perf_counter() - started
            self._record(request, str(response.status_code), surface, duration)
            response.headers[REQUEST_ID_HEADER] = request_id

            if surface != "static":
                log.info(
                    "keres",
                    method=request.method,
                    path=path,
                    route=route_template(request),
                    status=response.status_code,
                    duration_ms=round(duration * 1000, 2),
                    surface=surface,
                    htmx=request.headers.get("hx-request") == "true",
                )
            return response

    @staticmethod
    def _record(request: Request, status: str, surface: str, duration: float) -> None:
        route = route_template(request)
        http_requests_total.labels(
            method=request.method,
            route=route,
            status_class=status_class(int(status)),
            surface=surface,
        ).inc()
        http_request_duration_seconds.labels(
            method=request.method, route=route, surface=surface
        ).observe(duration)


class MethodOverrideMiddleware:
    """`_method` rejtett mezo alapjan PATCH/DELETE a HTML urlapokbol.

    A HTML urlap csak `GET` es `POST` metodust tud. A felulet viszont
    JavaScript nelkul is mukodokepes kell legyen (lasd TEMPLATE-CONTRACT), ezert
    a torles es az allapotvaltas urlapja `POST`-ot kuld egy
    `_method=DELETE|PATCH` mezovel. A HTMX ugyanazokra az utvonalakra kozvetlen
    `hx-delete`/`hx-patch` kerest ad - igy mindket ut ugyanoda er.

    Tiszta ASGI reteg, mert a kerestestet puffereli es visszajatssza: a
    `BaseHTTPMiddleware` ezt nem tudja megtenni anelkul, hogy a feldolgozo elol
    elfogyna a test.
    """

    ALLOWED = frozenset({"PATCH", "DELETE", "PUT"})
    FORM_TYPE = "application/x-www-form-urlencoded"

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        if not headers.get("content-type", "").startswith(self.FORM_TYPE):
            await self.app(scope, receive, send)
            return

        body, more = b"", True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                break
            body += message.get("body", b"")
            more = message.get("more_body", False)

        override = _extract_method(body)
        if override in self.ALLOWED:
            scope = dict(scope)
            scope["method"] = override

        replayed = False

        async def replay() -> Any:
            nonlocal replayed
            if replayed:
                return {"type": "http.disconnect"}
            replayed = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send)


def _extract_method(body: bytes) -> str | None:
    from urllib.parse import parse_qs

    try:
        parsed = parse_qs(body.decode("utf-8"), keep_blank_values=True)
    except UnicodeDecodeError:
        return None
    values = parsed.get("_method")
    return values[0].strip().upper() if values else None
