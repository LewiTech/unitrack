"""Urlapertelmezes: HTML bemenetbol tipusos ertek.

A HTML `datetime-local` mezo idozona nelkuli helyi idot kuld. A tarolas UTC-ben
tortenik, ezert itt tortenik a konverzio - egy helyen, hogy ne lehessen
elfelejteni. Ez a leggyakoribb rejtett hibaforras naptari funkcioknal.
"""

from __future__ import annotations

import datetime as dt

from app.errors import ValidationError
from app.web.filters import LOCAL_TZ


def parse_date(value: str | None, field: str, *, required: bool = True) -> dt.date | None:
    text = (value or "").strip()
    if not text:
        if required:
            raise ValidationError(
                "Add meg a datumot.", field_errors={field: "A datum megadasa kotelezo."}
            )
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(
            "A datum formatuma ervenytelen.",
            field_errors={field: "Varhato formatum: 2026-09-01."},
        ) from exc


def parse_local_datetime(
    value: str | None, field: str, *, required: bool = True
) -> dt.datetime | None:
    """`datetime-local` ertek -> UTC `datetime`."""
    text = (value or "").strip()
    if not text:
        if required:
            raise ValidationError(
                "Add meg az idopontot.",
                field_errors={field: "Az idopont megadasa kotelezo."},
            )
        return None
    try:
        naive = dt.datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(
            "Az idopont formatuma ervenytelen.",
            field_errors={field: "Varhato formatum: 2026-12-13 14:30."},
        ) from exc
    if naive.tzinfo is None:
        naive = naive.replace(tzinfo=LOCAL_TZ)
    return naive.astimezone(dt.UTC)


def parse_int(
    value: str | None,
    field: str,
    *,
    default: int | None = None,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int | None:
    text = (value or "").strip()
    if not text:
        return default
    try:
        number = int(text)
    except ValueError as exc:
        raise ValidationError(
            "Szamot adj meg.", field_errors={field: "Egesz szamot adj meg."}
        ) from exc
    if minimum is not None and number < minimum:
        raise ValidationError(
            f"Az ertek legalabb {minimum} legyen.",
            field_errors={field: f"Legalabb {minimum}."},
        )
    if maximum is not None and number > maximum:
        raise ValidationError(
            f"Az ertek legfeljebb {maximum} legyen.",
            field_errors={field: f"Legfeljebb {maximum}."},
        )
    return number


def parse_bool(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "on", "yes", "igen"}


def clean_text(value: str | None, *, limit: int = 300) -> str | None:
    text = (value or "").strip()
    return text[:limit] or None


def require_text(value: str | None, field: str, label: str, *, limit: int = 300) -> str:
    text = (value or "").strip()
    if not text:
        raise ValidationError(
            f"{label} megadasa kotelezo.", field_errors={field: f"{label} megadasa kotelezo."}
        )
    return text[:limit]
