"""Nezetmodellek: a template-ek ezeket kapjak, nem ORM-objektumokat.

Azert vannak kulon dataclass-ok, hogy a template ne hivjon adatbazist: minden
szamitott ertek (szamlalok, kovetkezo esemeny, hatralevo napok) itt all elo.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.models import ApiToken, Course, CourseEvent, JobRun, Note, Semester


@dataclass(slots=True)
class SemesterRow:
    semester: Semester
    course_count: int
    credit_total: int
    is_active: bool = False


@dataclass(slots=True)
class CourseRow:
    course: Course
    note_count: int
    event_count: int
    repo_count: int
    next_event: CourseEvent | None


@dataclass(slots=True)
class UpcomingEvent:
    event: CourseEvent
    course: Course
    days_until: int
    is_overdue: bool


@dataclass(slots=True)
class SearchHit:
    note: Note
    course: Course
    headline: str


@dataclass(slots=True)
class TokenRow:
    token: ApiToken


@dataclass(slots=True)
class JobRow:
    run: JobRun
