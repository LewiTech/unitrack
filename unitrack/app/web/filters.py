"""Jinja2 szurok es globalisok.

A megjelenitesi logika itt van es nem a template-ekben: igy egysegtesztelheto,
es a magyar datum-, szam- es idoformazas egy helyen valtozik. A tarolas UTC-ben
tortenik, a megjelenites `Europe/Budapest` ido szerint - a ketto nem keverheto.
"""

from __future__ import annotations

import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo

from app.models import (
    CourseKind,
    CourseStatus,
    EventKind,
    EventStatus,
    MaterialType,
    NoteStatus,
    RepoSyncStatus,
)

LOCAL_TZ = ZoneInfo("Europe/Budapest")

NOTE_STATUS_LABELS: dict[str, str] = {
    NoteStatus.PENDING: "Feldolgozasra var",
    NoteStatus.PROCESSING: "Feldolgozas alatt",
    NoteStatus.READY: "Kesz",
    NoteStatus.PARTIAL: "Reszben feldolgozva",
    NoteStatus.FAILED: "Feldolgozas sikertelen",
    NoteStatus.QUARANTINED: "Karantenban",
}
EVENT_KIND_LABELS: dict[str, str] = {
    EventKind.EXAM: "Vizsga",
    EventKind.ASSIGNMENT_DUE: "Beadasi hatarido",
    EventKind.CONSULTATION: "Konzultacio",
}
EVENT_STATUS_LABELS: dict[str, str] = {
    EventStatus.SCHEDULED: "Esedekes",
    EventStatus.DONE: "Kesz",
    EventStatus.MISSED: "Elmaradt",
    EventStatus.CANCELLED: "Lemondva",
}
COURSE_KIND_LABELS: dict[str, str] = {
    CourseKind.LECTURE: "Eloadas",
    CourseKind.PRACTICE: "Gyakorlat",
}
COURSE_STATUS_LABELS: dict[str, str] = {
    CourseStatus.PLANNED: "Tervezett",
    CourseStatus.ACTIVE: "Aktiv",
    CourseStatus.COMPLETED: "Teljesitve",
    CourseStatus.DROPPED: "Leadva",
}
REPO_STATUS_LABELS: dict[str, str] = {
    RepoSyncStatus.PENDING: "Adatok betoltese",
    RepoSyncStatus.SYNCING: "Frissites folyamatban",
    RepoSyncStatus.OK: "Friss",
    RepoSyncStatus.STALE: "Lehet, hogy elavult",
    RepoSyncStatus.RATE_LIMITED: "GitHub kerelmi limit",
    RepoSyncStatus.ERROR: "A GitHub most nem elerheto",
    RepoSyncStatus.NOT_FOUND: "A repo nem elerheto",
}
MATERIAL_TYPE_LABELS: dict[str, str] = {
    MaterialType.LINK: "Hivatkozas",
    MaterialType.FILE: "Fajl",
    MaterialType.VIDEO: "Video",
}


def _key(value: Any) -> str:
    return value.value if hasattr(value, "value") else str(value)


def _localize(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.UTC)
    return value.astimezone(LOCAL_TZ)


def hu_date(value: dt.date | dt.datetime | None) -> str:
    if value is None:
        return "-"
    if isinstance(value, dt.datetime):
        value = _localize(value).date()
    return f"{value.year}. {value.month:02d}. {value.day:02d}."


def hu_time(value: dt.datetime | None) -> str:
    if value is None:
        return "-"
    local = _localize(value)
    return f"{local.hour:02d}:{local.minute:02d}"


def hu_datetime(value: dt.datetime | None) -> str:
    if value is None:
        return "-"
    return f"{hu_date(value)} {hu_time(value)}"


def relative_time(value: dt.datetime | None, now: dt.datetime | None = None) -> str:
    """Emberi kozelito idojelzes - a degradalt allapot szovegehez."""
    if value is None:
        return "nincs adat"
    reference = now or dt.datetime.now(dt.UTC)
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.UTC)
    delta = reference - value
    future = delta.total_seconds() < 0
    seconds = int(abs(delta.total_seconds()))

    if seconds < 45:
        return "most" if not future else "hamarosan"
    if seconds < 90:
        amount, unit = 1, "perc"
    elif seconds < 3600:
        amount, unit = seconds // 60, "perc"
    elif seconds < 86_400:
        amount, unit = seconds // 3600, "ora"
    elif seconds < 2_592_000:
        amount, unit = seconds // 86_400, "nap"
    elif seconds < 31_536_000:
        amount, unit = seconds // 2_592_000, "honap"
    else:
        amount, unit = seconds // 31_536_000, "ev"
    return (
        f"{amount} {unit} mulva"
        if future
        else f"{amount} {unit}cal ezelott".replace("perccal", "perccel")
        .replace("oracal", "oraval")
        .replace("napcal", "nappal")
        .replace("honapcal", "honappal")
        .replace("evcal", "evvel")
    )


def filesize(value: int | None) -> str:
    if not value:
        return "-"
    size = float(value)
    for unit in ("B", "kB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f}".replace(".", ",") + f" {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def hu_number(value: int | float | None) -> str:
    if value is None:
        return "-"
    # Magyar helyesiras szerint az ezres csoportokat nem-torheto szokoz
    # (U+00A0) valasztja el, hogy a szam ne szakadjon ket sorba.
    return f"{int(value):,}".replace(",", "\u00a0")


def truncate_chars(value: str | None, length: int = 80, suffix: str = "…") -> str:
    text = (value or "").strip()
    if len(text) <= length:
        return text
    return text[: max(0, length - len(suffix))].rstrip() + suffix


def note_status_label(status: Any) -> str:
    return NOTE_STATUS_LABELS.get(_key(status), _key(status))


def event_kind_label(kind: Any) -> str:
    return EVENT_KIND_LABELS.get(_key(kind), _key(kind))


def event_status_label(status: Any) -> str:
    return EVENT_STATUS_LABELS.get(_key(status), _key(status))


def course_kind_label(kind: Any) -> str:
    return COURSE_KIND_LABELS.get(_key(kind), _key(kind))


def course_status_label(status: Any) -> str:
    return COURSE_STATUS_LABELS.get(_key(status), _key(status))


def repo_status_label(status: Any) -> str:
    return REPO_STATUS_LABELS.get(_key(status), _key(status))


def material_type_label(value: Any) -> str:
    return MATERIAL_TYPE_LABELS.get(_key(value), _key(value))


FILTERS = {
    "hu_date": hu_date,
    "hu_time": hu_time,
    "hu_datetime": hu_datetime,
    "relative_time": relative_time,
    "filesize": filesize,
    "hu_number": hu_number,
    "truncate_chars": truncate_chars,
}

GLOBALS = {
    "note_status_label": note_status_label,
    "event_kind_label": event_kind_label,
    "event_status_label": event_status_label,
    "course_kind_label": course_kind_label,
    "course_status_label": course_status_label,
    "repo_status_label": repo_status_label,
    "material_type_label": material_type_label,
}
