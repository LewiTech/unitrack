"""FastAPI fuggosegek: hitelesites, CSRF, session es kozos kontextus.

Ket belepesi pont van, ket hitelesitesi moddal:

* **bongeszo**: alairt session cookie + CSRF ellenorzes az allapotmodosito
  kereseken (dupla-beküldeses minta);
* **API**: `Authorization: Bearer ut_...` token, amit a `api_token` tabla hash
  alapjan old fel. A tokenre nincs CSRF-ellenorzes, mert nem cookie-alapu.
"""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import get_session
from app.errors import AuthenticationError, PermissionError_
from app.models import ApiToken, TokenScope, User
from app.security import read_session
from app.services import tokens as tokens_service

CSRF_COOKIE = "unitrack_csrf"
CSRF_HEADER = "X-CSRF-Token"
CSRF_FIELD = "_csrf"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})

SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


async def _user_from_cookie(
    request: Request, session: AsyncSession, settings: Settings
) -> User | None:
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        return None
    email = read_session(settings, token)
    if email is None:
        return None
    result = await session.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def _user_from_bearer(
    request: Request, session: AsyncSession
) -> tuple[User, ApiToken] | None:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    plaintext = header.split(" ", 1)[1].strip()
    if not plaintext:
        return None
    record = await tokens_service.resolve_token(session, plaintext)
    user = await session.get(User, record.user_id)
    if user is None:
        raise AuthenticationError("A tokenhez tartozo felhasznalo nem letezik.")
    return user, record


async def current_user_optional(
    request: Request, session: SessionDep, settings: SettingsDep
) -> User | None:
    """A bejelentkezett felhasznalo, ha van. Nem dob hibat."""
    bearer = await _user_from_bearer(request, session)
    if bearer is not None:
        request.state.token_scope = bearer[1].scope
        return bearer[0]
    user = await _user_from_cookie(request, session, settings)
    if user is not None:
        request.state.token_scope = TokenScope.WRITE
    return user


CurrentUserOptional = Annotated[User | None, Depends(current_user_optional)]


async def require_user(user: CurrentUserOptional) -> User:
    """Kotelezo hitelesites. A hibakezelo dont a valasz formajarol."""
    if user is None:
        raise AuthenticationError("Ehhez a muvelethez be kell jelentkezni.")
    return user


CurrentUser = Annotated[User, Depends(require_user)]


async def require_write_scope(request: Request, user: CurrentUser) -> User:
    """Iras: a `read` korű API token nem modosithat."""
    scope = getattr(request.state, "token_scope", TokenScope.WRITE)
    if scope is TokenScope.READ:
        raise PermissionError_("Ez a token csak olvasasra jogosult.")
    return user


WriteUser = Annotated[User, Depends(require_write_scope)]


# --------------------------------------------------------------------------- #
#  CSRF
# --------------------------------------------------------------------------- #
def issue_csrf_token() -> str:
    return secrets.token_urlsafe(24)


def csrf_token_for(request: Request) -> str:
    """A kereshez tartozo CSRF token; ha nincs, a middleware allit be ujat."""
    existing = getattr(request.state, "csrf_token", None)
    if isinstance(existing, str) and existing:
        return existing
    token = request.cookies.get(CSRF_COOKIE) or issue_csrf_token()
    request.state.csrf_token = token
    return token


async def verify_csrf(request: Request) -> None:
    """Dupla-bekuldeses CSRF ellenorzes a cookie-alapu kereseken."""
    if request.method in SAFE_METHODS:
        return
    if request.headers.get("authorization", "").lower().startswith("bearer "):
        return  # token-alapu keres: nincs cookie, nincs CSRF-kockazat

    cookie_token = request.cookies.get(CSRF_COOKIE)
    sent = request.headers.get(CSRF_HEADER)
    if sent is None:
        content_type = request.headers.get("content-type", "")
        if content_type.startswith(("application/x-www-form-urlencoded", "multipart/form-data")):
            form = await request.form()
            value = form.get(CSRF_FIELD)
            sent = value if isinstance(value, str) else None

    if not cookie_token or not sent or not secrets.compare_digest(cookie_token, sent):
        raise PermissionError_("A keres biztonsagi jelzoje ervenytelen. Toltsd ujra az oldalt.")


CsrfGuard = Annotated[None, Depends(verify_csrf)]
