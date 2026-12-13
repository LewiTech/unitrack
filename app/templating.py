"""A Jinja2 kornyezet osszeallitasa es a kozos template-kontextus.

Minden template nezetmodellt kap, nem ORM-objektumot (`app/web/viewmodels.py`). Ez a
modul az egyetlen hely, ahol az a szerzodes teljesul - igy nem fordulhat elo,
hogy egy uj oldal elfelejt atadni egy globalis valtozot.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates
from jinja2 import ChainableUndefined
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.deps import CSRF_COOKIE, csrf_token_for
from app.models import User
from app.services import dashboard as dashboard_service
from app.services import semesters as semesters_service

TEMPLATE_DIR = Path(__file__).parent / "web" / "templates"
STATIC_DIR = Path(__file__).parent / "web" / "static"

_templates: Jinja2Templates | None = None


def get_templates() -> Jinja2Templates:
    global _templates
    if _templates is None:
        from app.web.filters import FILTERS, GLOBALS

        _templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
        _templates.env.filters.update(FILTERS)
        _templates.env.globals.update(GLOBALS)
        _templates.env.trim_blocks = True
        _templates.env.lstrip_blocks = True
        # A lancolt eleres (pl. `note.course.title`) ne dobjon 500-at, ha az
        # ertek hianyzik - de a hianyt a template-tesztek kiszurik.
        _templates.env.undefined = ChainableUndefined
    return _templates


def is_htmx(request: Request) -> bool:
    return request.headers.get("hx-request", "").lower() == "true"


async def base_context(
    request: Request,
    session: AsyncSession,
    settings: Settings,
    user: User | None,
    *,
    nav_active: str = "",
) -> dict[str, Any]:
    """A szerzodes 1. szakasza: minden template-ben elerheto valtozok."""
    semesters: list[Any] = []
    active = None
    system = dashboard_service.SystemStatus()
    if user is not None:
        semesters = await semesters_service.list_semesters(session, user.id)
        active = semesters_service.pick_active(semesters)
        system = await dashboard_service.system_status(session, user.id)

    return {
        "request": request,
        "user": user,
        "nav_active": nav_active,
        "semesters": semesters,
        "active_semester": active,
        "system": system,
        "app_env": settings.env,
        "app_release": settings.release,
        "csrf_token": csrf_token_for(request),
    }


def render(
    request: Request,
    template: str,
    context: dict[str, Any],
    *,
    status_code: int = 200,
) -> Any:
    """Template renderelese; a CSRF cookie minden valasszal megerosodik."""
    response = get_templates().TemplateResponse(
        request=request, name=template, context=context, status_code=status_code
    )
    token = context.get("csrf_token") or csrf_token_for(request)
    response.set_cookie(
        CSRF_COOKIE,
        str(token),
        httponly=False,  # a HTMX-nek olvasnia kell a dupla-bekuldeses mintahoz
        samesite="lax",
        secure=request.url.scheme == "https",
        max_age=60 * 60 * 24,
        path="/",
    )
    return response
