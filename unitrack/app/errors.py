"""Hibakezeles: tartomanyi kivetelek es RFC 9457 "problem details" valasz.

Egy hiba harom helyen jelenik meg, es mindharom ugyanabbol a kivetelbol jon:
  * `/api/v1/*`  -> `application/problem+json` (RFC 9457),
  * HTMX fragment -> HTML toredek a hibas urlappal, 422/409 statusszal,
  * teljes oldal -> `error.html`.
"""

from __future__ import annotations

from typing import Any


class DomainError(Exception):
    """Minden uzleti hiba ose. A `status` a HTTP statuszkod."""

    status: int = 400
    code: str = "domain_error"
    title: str = "Hibas keres"

    def __init__(
        self,
        detail: str,
        *,
        field_errors: dict[str, str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.field_errors = field_errors or {}
        self.extra = extra or {}

    def to_problem(self, instance: str | None = None) -> dict[str, Any]:
        """RFC 9457 szerinti valasztest."""
        problem: dict[str, Any] = {
            "type": f"https://unitrack.local/problems/{self.code}",
            "title": self.title,
            "status": self.status,
            "detail": self.detail,
        }
        if instance:
            problem["instance"] = instance
        if self.field_errors:
            problem["errors"] = self.field_errors
        problem.update(self.extra)
        return problem


class NotFoundError(DomainError):
    status = 404
    code = "not_found"
    title = "A keresett eroforras nem talalhato"


class ValidationError(DomainError):
    status = 422
    code = "validation_error"
    title = "Ervenytelen adat"


class ConflictError(DomainError):
    status = 409
    code = "conflict"
    title = "Utkozo allapot"


class UnsupportedMediaTypeError(DomainError):
    status = 415
    code = "unsupported_media_type"
    title = "Nem tamogatott fajltipus"


class PayloadTooLargeError(DomainError):
    status = 413
    code = "payload_too_large"
    title = "A fajl tul nagy"


class AuthenticationError(DomainError):
    status = 401
    code = "unauthenticated"
    title = "Belepes szukseges"


class PermissionError_(DomainError):
    status = 403
    code = "forbidden"
    title = "Nincs jogosultsag"


class GoneError(DomainError):
    status = 410
    code = "gone"
    title = "Az eroforras mar nem elerheto"


class RateLimitedError(DomainError):
    status = 429
    code = "rate_limited"
    title = "Tul sok keres"


class DependencyUnavailableError(DomainError):
    """Kulso rendszer (objektumtar, GitHub) atmenetileg nem elerheto."""

    status = 503
    code = "dependency_unavailable"
    title = "Egy hatterszolgaltatas nem elerheto"


HU_STATUS_TITLES: dict[int, str] = {
    400: "Hibas keres",
    401: "Belepes szukseges",
    403: "Nincs jogosultsag",
    404: "Az oldal nem talalhato",
    405: "Nem tamogatott muvelet",
    409: "Utkozo allapot",
    410: "Az eroforras mar nem elerheto",
    413: "A fajl tul nagy",
    415: "Nem tamogatott fajltipus",
    422: "Ervenytelen adat",
    429: "Tul sok keres",
    500: "Varatlan hiba tortent",
    503: "A szolgaltatas atmenetileg nem elerheto",
}
