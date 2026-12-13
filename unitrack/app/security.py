"""Belepteto es jelszokezelo segedfunkciok.

A rendszer egyhasznalos: nincs regisztracio es nincs szerepkorkezeles. A
jelszo hash-e kornyezeti valtozobol jon (`UNITRACK_OWNER_PASSWORD_HASH`), igy
a repoban es a kontenerkepben sem jelszo, sem hash nincs.
"""

from __future__ import annotations

import hmac
import secrets
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import Settings

_hasher = PasswordHasher()


def hash_password(plain: str) -> str:
    """Argon2id hash eloallitasa. A `make hash-password` ezt hivja."""
    return _hasher.hash(plain)


def verify_password(plain: str, stored_hash: str) -> bool:
    """Jelszo ellenorzese. Ures hash eseten a belepes mindig elbukik."""
    if not stored_hash:
        return False
    try:
        return _hasher.verify(stored_hash, plain)
    except (VerifyMismatchError, InvalidHashError):
        return False


def _serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(
        secret_key=settings.secret_key.get_secret_value(),
        salt="unitrack-session",
    )


def issue_session(settings: Settings, email: str) -> str:
    """Alairt session token kiadasa (szerveroldali tarolas nelkul)."""
    return _serializer(settings).dumps({"sub": email})


def read_session(settings: Settings, token: str) -> str | None:
    """A session token ellenorzese; visszaadja a felhasznalo azonositojat."""
    try:
        data: Any = _serializer(settings).loads(token, max_age=settings.session_max_age_seconds)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict):
        return None
    subject = data.get("sub")
    return subject if isinstance(subject, str) else None


def compare_token(provided: str, expected: str) -> bool:
    """Idoallando osszehasonlitas az ICS feed tokenhez."""
    if not expected:
        return False
    return hmac.compare_digest(provided.encode(), expected.encode())


def generate_token(length: int = 32) -> str:
    return secrets.token_urlsafe(length)
