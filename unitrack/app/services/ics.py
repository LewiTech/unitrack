"""ICS (iCalendar) feed a vizsgakrol es a hataridokrol.

Ez a rendszer masodik kulso integracios pontja: a hallgato sajat
naptarprogramja (Google Calendar, Apple Calendar) iratkozik fel ra.
Tervezesi dontesek:

* **capability URL**: a token az utvonalban van (`/calendar/{token}.ics`),
  mert a naptarprogramok nem tudnak fejlecet kuldeni. Hibas tokenre 404
  megy ures tortelekkel - igy a vegpont nem szivarogtat letezesi informaciot.
* **stabil UID**: az esemeny azonositojara epul, igy a frissites nem
  duplikalja az esemenyt a mar feliratkozott naptarakban.
* **lemondott esemeny**: nem marad ki, hanem `STATUS:CANCELLED`-del megy ki,
  hogy a mar letoltott naptarakbol is eltunjon.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid

from icalendar import Alarm, Calendar, Event
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Course, CourseEvent, EventKind, EventStatus, Semester

PRODID = "-//UniTrack//Egyetemi tanulmanykoveto//HU"
HISTORY_DAYS = 90
ALARM_BEFORE: dict[EventKind, dt.timedelta] = {
    EventKind.EXAM: dt.timedelta(days=-1),
    EventKind.ASSIGNMENT_DUE: dt.timedelta(hours=-3),
    EventKind.CONSULTATION: dt.timedelta(hours=-1),
}
KIND_PREFIX: dict[EventKind, str] = {
    EventKind.EXAM: "Vizsga",
    EventKind.ASSIGNMENT_DUE: "Hatarido",
    EventKind.CONSULTATION: "Konzultacio",
}


def event_uid(event_id: uuid.UUID) -> str:
    return f"{event_id}@unitrack"


async def collect_events(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    kinds: list[EventKind] | None = None,
    now: dt.datetime | None = None,
) -> list[tuple[CourseEvent, Course]]:
    reference = now or dt.datetime.now(dt.UTC)
    stmt = (
        select(CourseEvent, Course)
        .join(Course, Course.id == CourseEvent.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(
            Semester.user_id == user_id,
            CourseEvent.starts_at >= reference - dt.timedelta(days=HISTORY_DAYS),
        )
        .order_by(CourseEvent.starts_at)
    )
    if kinds:
        stmt = stmt.where(CourseEvent.kind.in_(kinds))
    rows = (await session.execute(stmt)).all()
    return [(event, course) for event, course in rows]


def build_calendar(
    rows: list[tuple[CourseEvent, Course]], *, now: dt.datetime | None = None
) -> bytes:
    reference = now or dt.datetime.now(dt.UTC)
    calendar = Calendar()
    calendar.add("prodid", PRODID)
    calendar.add("version", "2.0")
    calendar.add("calscale", "GREGORIAN")
    calendar.add("method", "PUBLISH")
    calendar.add("x-wr-calname", "UniTrack - vizsgak es hataridok")
    calendar.add("x-wr-timezone", "Europe/Budapest")

    for event, course in rows:
        entry = Event()
        prefix = KIND_PREFIX.get(event.kind, "Esemeny")
        entry.add("uid", event_uid(event.id))
        entry.add("summary", f"{prefix}: {course.code} - {event.title}")
        entry.add("dtstamp", reference)
        entry.add("last-modified", event.updated_at or reference)
        # A SEQUENCE a modositas szamlaloja: a naptarprogram ebbol tudja,
        # hogy a mar letoltott esemenyt frissitenie kell.
        entry.add("sequence", _sequence_for(event))

        if event.all_day:
            entry.add("dtstart", event.starts_at.date())
            end_date = (event.ends_at or event.starts_at).date() + dt.timedelta(days=1)
            entry.add("dtend", end_date)
        else:
            entry.add("dtstart", event.starts_at)
            entry.add("dtend", event.ends_at or event.starts_at + dt.timedelta(hours=1))

        if event.location:
            entry.add("location", event.location)
        description_parts = [f"Targy: {course.title} ({course.code})"]
        if event.description:
            description_parts.append(event.description)
        entry.add("description", "\n\n".join(description_parts))

        if event.status is EventStatus.CANCELLED:
            entry.add("status", "CANCELLED")
        elif event.status is EventStatus.DONE:
            entry.add("status", "CONFIRMED")
            entry.add("categories", ["teljesitve"])
        else:
            entry.add("status", "CONFIRMED")
            if event.starts_at > reference:
                entry.add_component(_alarm_for(event))

        calendar.add_component(entry)

    return calendar.to_ical()  # type: ignore[no-any-return]


def _alarm_for(event: CourseEvent) -> Alarm:
    alarm = Alarm()
    alarm.add("action", "DISPLAY")
    alarm.add("description", f"Hamarosan: {event.title}")
    alarm.add("trigger", ALARM_BEFORE.get(event.kind, dt.timedelta(hours=-1)))
    return alarm


def _sequence_for(event: CourseEvent) -> int:
    """A modositas idopontja masodpercben: monoton novo szamla.

    A naptarprogram ebbol tudja, hogy a mar letoltott esemenyt frissitenie
    kell. Mindket mezo kotelezo a semaban, ezert nincs hianyzo ertek.
    """
    return int((event.updated_at or event.created_at).timestamp())


def etag_for(rows: list[tuple[CourseEvent, Course]]) -> str:
    """Eros ETag a tartalombol: valtozatlan feed eseten 304 mehet vissza."""
    digest = hashlib.sha256()
    for event, _course in rows:
        updated = event.updated_at or event.created_at
        digest.update(str(event.id).encode())
        digest.update(str(updated).encode())
        digest.update(str(event.status).encode())
    return f'"{digest.hexdigest()[:32]}"'
