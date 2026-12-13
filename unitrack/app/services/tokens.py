"""API tokenek: a gepi (nem bongeszos) belepesi pont hitelesitese.

A token nyers erteke **egyetlen alkalommal**, a letrehozas valaszaban jelenik
meg; az adatbazisban csak SHA-256 hash van. A `prefix` a listaban megjelenik,
hogy a felhasznalo azonositani tudja a tokenjeit anelkul, hogy a titkot
tarolnank.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import secrets
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AuthenticationError, NotFoundError
from app.models import ApiToken, TokenScope

# Felismerheto elotag, NEM titok: ettol lehet a szivargas-vizsgalo
# (gitleaks) szabalyaval kiszurni a veletlenul commitolt tokeneket.
TOKEN_PREFIX = "ut_"  # noqa: S105 - elotag, nem jelszo


@dataclass(frozen=True, slots=True)
class IssuedToken:
    record: ApiToken
    plaintext: str


def hash_token(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode()).hexdigest()


async def list_tokens(session: AsyncSession, user_id: uuid.UUID) -> list[ApiToken]:
    result = await session.execute(
        select(ApiToken)
        .where(ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None))
        .order_by(ApiToken.created_at.desc())
    )
    return list(result.scalars())


async def create_token(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    name: str,
    scope: TokenScope = TokenScope.READ,
    expires_in_days: int | None = None,
) -> IssuedToken:
    plaintext = TOKEN_PREFIX + secrets.token_urlsafe(32)
    record = ApiToken(
        user_id=user_id,
        name=(name or "Nevtelen token").strip()[:200],
        prefix=plaintext[:8],
        token_hash=hash_token(plaintext),
        scope=scope,
        expires_at=(
            dt.datetime.now(dt.UTC) + dt.timedelta(days=expires_in_days)
            if expires_in_days
            else None
        ),
    )
    session.add(record)
    await session.flush()
    return IssuedToken(record=record, plaintext=plaintext)


async def revoke_token(session: AsyncSession, token_id: uuid.UUID) -> ApiToken:
    record = await session.get(ApiToken, token_id)
    if record is None:
        raise NotFoundError("Nincs ilyen token.")
    record.revoked_at = dt.datetime.now(dt.UTC)
    await session.flush()
    return record


async def resolve_token(
    session: AsyncSession, plaintext: str, *, now: dt.datetime | None = None
) -> ApiToken:
    """A bearer token feloldasa. Minden hibaag ugyanazt a valaszt adja."""
    reference = now or dt.datetime.now(dt.UTC)
    result = await session.execute(
        select(ApiToken).where(ApiToken.token_hash == hash_token(plaintext))
    )
    record = result.scalar_one_or_none()
    if record is None or record.revoked_at is not None:
        raise AuthenticationError("Ervenytelen vagy visszavont API token.")
    if record.expires_at is not None and record.expires_at <= reference:
        raise AuthenticationError("Lejart API token.")
    record.last_used_at = reference
    await session.flush()
    return record
