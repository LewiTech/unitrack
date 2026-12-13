"""HTML utvonalak es HTMX fragmensek.

Alapelv: **minden oldal mukodik JavaScript nelkul is.** A HTMX csak reszleges
csereket gyorsit; ha nincs `Hx-Request` fejlec, a vegpont teljes oldalt vagy
`303` atiranyitast ad. Ezert tud a `curl`-fustteszt es az E2E teszt is
ugyanazokon az utvonalakon kozlekedni.

A fragmens- es a teljes-oldal utvonalak **ugyanazt a Jinja makrot** renderelik,
igy nincs kettos igazsag a markupban (lasd TEMPLATE-CONTRACT 5. szakasz).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Form, Query, Request, Response, UploadFile
from fastapi.responses import RedirectResponse

from app.deps import (
    CSRF_COOKIE,
    CsrfGuard,
    CurrentUser,
    CurrentUserOptional,
    SessionDep,
    SettingsDep,
    csrf_token_for,
)
from app.errors import (
    AuthenticationError,
    DomainError,
    NotFoundError,
    ValidationError,
)
from app.models import (
    CourseKind,
    CourseStatus,
    EventKind,
    EventStatus,
    MaterialType,
    User,
)
from app.observability import get_logger
from app.queue import enqueue_note_process, enqueue_repo_sync
from app.security import issue_session, verify_password
from app.services import courses as courses_service
from app.services import dashboard as dashboard_service
from app.services import events as events_service
from app.services import jobs as jobs_service
from app.services import materials as materials_service
from app.services import notes as notes_service
from app.services import ownership
from app.services import repos as repos_service
from app.services import search as search_service
from app.services import semesters as semesters_service
from app.services import tokens as tokens_service
from app.storage import get_storage
from app.templating import base_context, get_templates, is_htmx, render
from app.web import forms
from app.web.viewmodels import CourseRow, SearchHit, SemesterRow, UpcomingEvent

log = get_logger(__name__)
router = APIRouter(include_in_schema=False)

VALID_TABS = ("notes", "materials", "events", "repos")


def _fragment(request: Request, template: str, context: dict[str, Any], status: int = 200) -> Any:
    context.setdefault("request", request)
    context.setdefault("csrf_token", csrf_token_for(request))
    return get_templates().TemplateResponse(
        request=request, name=template, context=context, status_code=status
    )


def _see_other(url: str) -> RedirectResponse:
    return RedirectResponse(url=url, status_code=303)


async def _reusable_user(session: SessionDep, user_id: uuid.UUID) -> User:
    """A felhasznalo ujratoltese a hibaagon.

    Vegso vedelemkent: ha egy utkozes miatt megis `session.rollback()` futott,
    a korabban betoltott ORM objektumok lejartak, es a hibaoldal renderelese
    lusta betoltest valtana ki. Ezert azonositobol toltjuk ujra.
    """
    refreshed = await session.get(User, user_id)
    if refreshed is None:
        raise AuthenticationError("A felhasznalo nem talalhato.")
    return refreshed


# --------------------------------------------------------------------------- #
#  Belepes
# --------------------------------------------------------------------------- #
@router.get("/login")
async def login_page(
    request: Request, session: SessionDep, settings: SettingsDep, user: CurrentUserOptional
) -> Any:
    if user is not None:
        return _see_other("/")
    context = await base_context(request, session, settings, None, nav_active="")
    context.update({"error": None, "email": ""})
    return render(request, "login.html", context)


@router.post("/login")
async def login_submit(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    _: CsrfGuard,
    email: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
) -> Any:
    from sqlalchemy import select

    result = await session.execute(select(User).where(User.email == email.strip().lower()))
    account = result.scalar_one_or_none()

    if account is None or not verify_password(password, account.password_hash):
        # Egyetlen, azonos hibauzenet: nem derul ki, letezik-e a fiok.
        log.info("sikertelen_belepes", email_megadva=bool(email))
        context = await base_context(request, session, settings, None)
        context.update({"error": "Hibas e-mail cim vagy jelszo.", "email": email.strip()})
        return render(request, "login.html", context, status_code=401)

    response = _see_other("/")
    response.set_cookie(
        settings.session_cookie_name,
        issue_session(settings, account.email),
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        max_age=settings.session_max_age_seconds,
        path="/",
    )
    log.info("sikeres_belepes", user_id=str(account.id))
    return response


@router.post("/logout")
async def logout(request: Request, settings: SettingsDep, _: CsrfGuard) -> Any:
    response = _see_other("/login")
    response.delete_cookie(settings.session_cookie_name, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return response


# --------------------------------------------------------------------------- #
#  Attekintes
# --------------------------------------------------------------------------- #
@router.get("/")
async def dashboard(
    request: Request, session: SessionDep, settings: SettingsDep, user: CurrentUser
) -> Any:
    context = await base_context(request, session, settings, user, nav_active="dashboard")
    upcoming = await events_service.list_upcoming(session, user.id)
    context.update(
        {
            "upcoming": [
                UpcomingEvent(
                    event=item.event,
                    course=item.course,
                    days_until=item.days_until,
                    is_overdue=item.is_overdue,
                )
                for item in upcoming
            ],
            "stats": await dashboard_service.dashboard_stats(session, user.id),
            "recent_notes": await dashboard_service.recent_notes(session, user.id),
        }
    )
    return render(request, "dashboard.html", context)


@router.get("/fragments/system-banner")
async def system_banner(
    request: Request, session: SessionDep, settings: SettingsDep, user: CurrentUser
) -> Any:
    state = await dashboard_service.system_status(session, user.id)
    return _fragment(request, "partials/system_banner.html", {"system": state})


# --------------------------------------------------------------------------- #
#  Szemeszterek
# --------------------------------------------------------------------------- #
async def _semester_rows(session: SessionDep, user: User) -> list[SemesterRow]:
    semesters = await semesters_service.list_semesters(session, user.id)
    counts = await semesters_service.course_counts(session, [item.id for item in semesters])
    active = semesters_service.pick_active(semesters)
    return [
        SemesterRow(
            semester=item,
            course_count=int(counts.get(item.id, (0, 0))[0]),
            credit_total=int(counts.get(item.id, (0, 0))[1]),
            is_active=active is not None and active.id == item.id,
        )
        for item in semesters
    ]


@router.get("/semesters")
async def semesters_page(
    request: Request, session: SessionDep, settings: SettingsDep, user: CurrentUser
) -> Any:
    context = await base_context(request, session, settings, user, nav_active="semesters")
    context.update({"rows": await _semester_rows(session, user), "form_errors": {}, "values": {}})
    return render(request, "semesters.html", context)


@router.post("/semesters")
async def semesters_create(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    user: CurrentUser,
    _: CsrfGuard,
    code: Annotated[str, Form()] = "",
    start_date: Annotated[str, Form()] = "",
    end_date: Annotated[str, Form()] = "",
    label: Annotated[str, Form()] = "",
) -> Any:
    values = {"code": code, "start_date": start_date, "end_date": end_date, "label": label}
    user_id = user.id
    try:
        start = forms.parse_date(start_date, "start_date")
        end = forms.parse_date(end_date, "end_date")
        assert start is not None and end is not None
        semester = await semesters_service.create_semester(
            session, user.id, code=code, start_date=start, end_date=end, label=label
        )
    except DomainError as error:
        user = await _reusable_user(session, user_id)
        context = await base_context(request, session, settings, user, nav_active="semesters")
        context.update(
            {
                "rows": await _semester_rows(session, user),
                "form_errors": error.field_errors or {"code": error.detail},
                "values": values,
            }
        )
        return render(request, "semesters.html", context, status_code=error.status)
    return _see_other(f"/semesters/{semester.id}")


@router.post("/semesters/{semester_id}/archive")
async def semester_archive(
    semester_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    _: CsrfGuard,
    archived: Annotated[str, Form()] = "1",
) -> Any:
    await ownership.owned_semester(session, user, semester_id)
    await semesters_service.update_semester(
        session, semester_id, is_archived=forms.parse_bool(archived)
    )
    return _see_other("/semesters")


# --------------------------------------------------------------------------- #
#  Szemeszter nezet: targylista
# --------------------------------------------------------------------------- #
def _parse_filters(
    status_raw: str | None, kind_raw: str | None, q: str | None
) -> tuple[CourseStatus | None, CourseKind | None, str | None, dict[str, str]]:
    course_status = CourseStatus(status_raw) if status_raw else None
    kind = CourseKind(kind_raw) if kind_raw else None
    query = (q or "").strip() or None
    return (
        course_status,
        kind,
        query,
        {"status": status_raw or "", "kind": kind_raw or "", "q": query or ""},
    )


async def _course_rows(
    session: SessionDep,
    semester_id: uuid.UUID,
    *,
    course_status: CourseStatus | None,
    kind: CourseKind | None,
    query: str | None,
) -> list[CourseRow]:
    aggregates = await courses_service.list_course_aggregates(
        session, semester_id, status=course_status, kind=kind, query=query
    )
    return [
        CourseRow(
            course=item.course,
            note_count=item.note_count,
            event_count=item.event_count,
            repo_count=item.repo_count,
            next_event=item.next_event,
        )
        for item in aggregates
    ]


@router.get("/semesters/{semester_id}")
async def semester_detail(
    semester_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    user: CurrentUser,
    status_raw: Annotated[str | None, Query(alias="status")] = None,
    kind_raw: Annotated[str | None, Query(alias="kind")] = None,
    q: Annotated[str | None, Query()] = None,
) -> Any:
    semester = await ownership.owned_semester(session, user, semester_id)
    course_status, kind, query, filters = _parse_filters(status_raw, kind_raw, q)
    rows = await _course_rows(
        session, semester_id, course_status=course_status, kind=kind, query=query
    )
    total = await courses_service.credit_total(session, semester_id)

    if is_htmx(request):
        return _fragment(
            request,
            "partials/course_list.html",
            {"rows": rows, "credit_total": total, "filters": filters, "semester": semester},
        )

    context = await base_context(request, session, settings, user, nav_active="semesters")
    context.update(
        {
            "semester": semester,
            "rows": rows,
            "filters": filters,
            "credit_total": total,
            "form_errors": {},
            "values": {},
        }
    )
    return render(request, "semester_detail.html", context)


@router.get("/semesters/{semester_id}/courses/new")
async def course_form(
    semester_id: uuid.UUID, request: Request, session: SessionDep, user: CurrentUser
) -> Any:
    semester = await ownership.owned_semester(session, user, semester_id)
    return _fragment(
        request,
        "partials/course_form.html",
        {"semester": semester, "form_errors": {}, "values": {}},
    )


@router.post("/semesters/{semester_id}/courses")
async def course_create(
    semester_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    user: CurrentUser,
    _: CsrfGuard,
    code: Annotated[str, Form()] = "",
    title: Annotated[str, Form()] = "",
    credits: Annotated[str, Form()] = "0",
    kind: Annotated[str, Form()] = CourseKind.LECTURE.value,
    instructor_name: Annotated[str, Form()] = "",
) -> Any:
    semester = await ownership.owned_semester(session, user, semester_id)
    user_id = user.id
    values = {
        "code": code,
        "title": title,
        "credits": credits,
        "kind": kind,
        "instructor_name": instructor_name,
    }
    try:
        credit_value = forms.parse_int(credits, "credits", default=0, minimum=0, maximum=30)
        course = await courses_service.create_course(
            session,
            semester_id,
            code=code,
            title=title,
            credits=credit_value or 0,
            kind=CourseKind(kind),
            instructor_name=instructor_name,
        )
    except (DomainError, ValueError) as exc:
        # A `ValueError` a `CourseKind(kind)` ervenytelen ertekebol johet,
        # a `DomainError` a szolgaltatasretegbol (utkozo kod, hianyzo mezo).
        error: DomainError = (
            exc
            if isinstance(exc, DomainError)
            else ValidationError(
                "Ervenytelen targytipus.", field_errors={"kind": "Valassz tipust."}
            )
        )
        user = await _reusable_user(session, user_id)
        if is_htmx(request):
            semester = await ownership.owned_semester(session, user, semester_id)
            return _fragment(
                request,
                "partials/course_form.html",
                {
                    "semester": semester,
                    "form_errors": error.field_errors or {"code": error.detail},
                    "values": values,
                },
                status=error.status,
            )
        raise error from exc

    await session.commit()
    total = await courses_service.credit_total(session, semester_id)
    row = CourseRow(course=course, note_count=0, event_count=0, repo_count=0, next_event=None)

    if is_htmx(request):
        # A valasz a uj sor + egy `hx-swap-oob` kreditosszeg (H2 interakcio).
        return _fragment(
            request,
            "partials/course_row.html",
            {"row": row, "credit_total": total, "semester": semester},
            status=201,
        )
    return _see_other(f"/semesters/{semester_id}")


@router.patch("/courses/{course_id}/edit")
async def course_edit(
    course_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    _: CsrfGuard,
    status_value: Annotated[str, Form(alias="status")] = "",
    grade: Annotated[str, Form()] = "",
    title: Annotated[str, Form()] = "",
    credits: Annotated[str, Form()] = "",
    instructor_name: Annotated[str, Form()] = "",
) -> Any:
    """H3: targy modositasa a listabol vagy a reszletes nezet fejlecebol."""
    course = await ownership.owned_course(session, user, course_id)
    new_status = CourseStatus(status_value) if status_value else None
    grade_given = grade != ""
    grade_value = forms.parse_int(grade, "grade", minimum=1, maximum=5) if grade_given else None

    course = await courses_service.update_course(
        session,
        course_id,
        title=forms.clean_text(title) if title else None,
        credits=forms.parse_int(credits, "credits", minimum=0, maximum=30) if credits else None,
        instructor_name=instructor_name if instructor_name else None,
        status=new_status,
        grade=grade_value,
        grade_provided=grade_given,
    )
    await session.commit()

    if not is_htmx(request):
        return _see_other(f"/semesters/{course.semester_id}")

    rows = await _course_rows(
        session, course.semester_id, course_status=None, kind=None, query=None
    )
    row = next((item for item in rows if item.course.id == course_id), None)
    total = await courses_service.credit_total(session, course.semester_id)
    return _fragment(
        request,
        "partials/course_row.html",
        {"row": row, "credit_total": total, "semester": None},
    )


@router.delete("/courses/{course_id}")
async def course_delete(
    course_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    _: CsrfGuard,
) -> Any:
    course = await ownership.owned_course(session, user, course_id)
    semester_id = course.semester_id
    await courses_service.delete_course(session, course_id)
    if not is_htmx(request):
        return _see_other(f"/semesters/{semester_id}")
    return Response(status_code=200)


@router.patch("/courses/{course_id}/status")
async def course_status_change(
    course_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    _: CsrfGuard,
    status_value: Annotated[str, Form(alias="status")] = "",
) -> Any:
    """H3: allapotvaltas a targylistabol, egyetlen sor cserejevel."""
    course = await ownership.owned_course(session, user, course_id)
    try:
        new_status = CourseStatus(status_value)
    except ValueError as exc:
        raise ValidationError("Ervenytelen allapot.") from exc
    course = await courses_service.update_course(session, course_id, status=new_status)
    await session.commit()
    rows = await _course_rows(
        session, course.semester_id, course_status=None, kind=None, query=None
    )
    row = next((item for item in rows if item.course.id == course_id), None)
    total = await courses_service.credit_total(session, course.semester_id)
    return _fragment(
        request,
        "partials/course_row.html",
        {"row": row, "credit_total": total, "semester": None},
    )


# --------------------------------------------------------------------------- #
#  Targy reszletes nezet
# --------------------------------------------------------------------------- #
async def _tab_context(session: SessionDep, course_id: uuid.UUID, tab: str) -> dict[str, Any]:
    data: dict[str, Any] = {"notes": [], "materials": [], "events": [], "repos": []}
    if tab == "notes":
        data["notes"] = await notes_service.list_notes(session, course_id)
    elif tab == "materials":
        data["materials"] = await materials_service.list_materials(session, course_id)
    elif tab == "events":
        data["events"] = await events_service.list_events(session, course_id)
    elif tab == "repos":
        data["repos"] = await repos_service.list_repo_links(session, course_id)
    return data


@router.get("/courses/{course_id}")
async def course_detail(
    course_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    user: CurrentUser,
    tab: Annotated[str, Query()] = "notes",
    material_type: Annotated[str, Query()] = MaterialType.LINK.value,
) -> Any:
    course = await ownership.owned_course(session, user, course_id)
    active_tab = tab if tab in VALID_TABS else "notes"
    semester = await semesters_service.get_semester(session, course.semester_id)

    context = await base_context(request, session, settings, user, nav_active="semesters")
    context.update(
        {
            "course": course,
            "semester": semester,
            "tab": active_tab,
            "form_errors": {},
            "values": {},
            # JS nelkuli anyag-tipusvalto: a query parameter donti el, melyik
            # mezocsoport latszik (HTMX-szel ugyanezt a H14 fragmens adja).
            "material_type": _material_type_or_default(material_type),
        }
    )
    context.update(await _tab_context(session, course_id, active_tab))
    return render(request, "course_detail.html", context)


def _material_type_or_default(value: str) -> MaterialType:
    try:
        return MaterialType(value)
    except ValueError:
        return MaterialType.LINK


@router.get("/courses/{course_id}/tab/{tab}")
async def course_tab(
    course_id: uuid.UUID,
    tab: str,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
) -> Any:
    """H4: fulvaltas - csak a panel cserelodik, az URL megoszthato marad."""
    course = await ownership.owned_course(session, user, course_id)
    if tab not in VALID_TABS:
        raise NotFoundError("Nincs ilyen ful.")
    context: dict[str, Any] = {"course": course}
    context.update(await _tab_context(session, course_id, tab))
    return _fragment(request, f"partials/tab_{tab}.html", context)


# --------------------------------------------------------------------------- #
#  Jegyzetek (H5, H6, H7)
# --------------------------------------------------------------------------- #
@router.post("/courses/{course_id}/notes")
async def note_upload(
    course_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    user: CurrentUser,
    _: CsrfGuard,
    file: UploadFile | None = None,
    title: Annotated[str, Form()] = "",
) -> Any:
    course = await ownership.owned_course(session, user, course_id)
    if file is None or not file.filename:
        raise ValidationError(
            "Valassz fajlt a feltolteshez.", field_errors={"file": "Nincs kivalasztott fajl."}
        )
    data = await file.read()
    note = await notes_service.create_note(
        session,
        get_storage(settings),
        course_id,
        filename=file.filename,
        declared_mime=file.content_type,
        data=data,
        max_bytes=settings.max_upload_bytes,
        title=title,
    )
    await session.commit()
    await enqueue_note_process(note.id)

    if is_htmx(request):
        return _fragment(
            request, "partials/note_row.html", {"note": note, "course": course}, status=201
        )
    return _see_other(f"/courses/{course_id}?tab=notes")


@router.get("/courses/{course_id}/notes/{note_id}/row")
async def note_row(
    course_id: uuid.UUID,
    note_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
) -> Any:
    """H6: a pollozott jegyzetsor.

    A makro vegallapotban nem ad `hx-trigger`-t, igy a pollozas magatol leall.
    """
    course = await ownership.owned_course(session, user, course_id)
    note = await ownership.owned_note(session, user, note_id)
    return _fragment(request, "partials/note_row.html", {"note": note, "course": course})


@router.post("/notes/{note_id}/reprocess")
async def note_reprocess(
    note_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    _: CsrfGuard,
) -> Any:
    """H7: ujraprobalkozas - a valasz visszakapcsolja a pollozast."""
    note = await ownership.owned_note(session, user, note_id)
    course = await ownership.owned_course(session, user, note.course_id)
    note = await notes_service.request_reprocess(session, note_id)
    await session.commit()
    await enqueue_note_process(note_id)
    if is_htmx(request):
        return _fragment(request, "partials/note_row.html", {"note": note, "course": course})
    return _see_other(f"/courses/{course.id}?tab=notes")


@router.delete("/notes/{note_id}")
async def note_delete(
    note_id: uuid.UUID, session: SessionDep, user: CurrentUser, _: CsrfGuard
) -> Response:
    await ownership.owned_note(session, user, note_id)
    await notes_service.delete_note(session, note_id)
    return Response(status_code=200)


# --------------------------------------------------------------------------- #
#  Oktatoi anyagok (H14)
# --------------------------------------------------------------------------- #
@router.get("/courses/{course_id}/materials/fields")
async def material_fields(
    course_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    type: Annotated[str, Query()] = MaterialType.LINK.value,
) -> Any:
    await ownership.owned_course(session, user, course_id)
    try:
        material_type = MaterialType(type)
    except ValueError:
        material_type = MaterialType.LINK
    return _fragment(request, "partials/material_fields.html", {"material_type": material_type})


@router.post("/courses/{course_id}/materials")
async def material_create(
    course_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    user: CurrentUser,
    _: CsrfGuard,
    title: Annotated[str, Form()] = "",
    material_type: Annotated[str, Form()] = MaterialType.LINK.value,
    url: Annotated[str, Form()] = "",
    source_label: Annotated[str, Form()] = "",
    file: UploadFile | None = None,
) -> Any:
    course = await ownership.owned_course(session, user, course_id)
    try:
        kind = MaterialType(material_type)
    except ValueError as exc:
        raise ValidationError("Ervenytelen anyagtipus.") from exc

    storage_key: str | None = None
    mime_type: str | None = None
    size_bytes: int | None = None
    if kind is MaterialType.FILE:
        if file is None or not file.filename:
            raise ValidationError(
                "Valassz fajlt.", field_errors={"file": "Nincs kivalasztott fajl."}
            )
        from app.ids import new_id
        from app.services.files import inspect_upload

        data = await file.read()
        inspection = inspect_upload(
            data,
            filename=file.filename,
            declared_mime=file.content_type,
            max_bytes=settings.max_upload_bytes,
        )
        material_id = new_id()
        storage_key = f"materials/{course_id}/{material_id}/file{inspection.extension}"
        await get_storage(settings).put(storage_key, data, inspection.declared_mime)
        mime_type = inspection.declared_mime
        size_bytes = inspection.size_bytes

    material = await materials_service.create_material(
        session,
        course_id,
        title=title,
        material_type=kind,
        url=url,
        storage_key=storage_key,
        mime_type=mime_type,
        size_bytes=size_bytes,
        source_label=source_label,
    )
    if is_htmx(request):
        return _fragment(
            request,
            "partials/material_row.html",
            {"material": material, "course": course},
            status=201,
        )
    return _see_other(f"/courses/{course_id}?tab=materials")


@router.delete("/materials/{material_id}")
async def material_delete(
    material_id: uuid.UUID, session: SessionDep, user: CurrentUser, _: CsrfGuard
) -> Response:
    await ownership.owned_material(session, user, material_id)
    storage_key = await materials_service.delete_material(session, material_id)
    if storage_key:
        from app.models import PendingDeletion

        session.add(PendingDeletion(storage_key=storage_key, reason="material_deleted"))
    return Response(status_code=200)


# --------------------------------------------------------------------------- #
#  Esemenyek (H8)
# --------------------------------------------------------------------------- #
@router.post("/courses/{course_id}/events")
async def event_create(
    course_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    _: CsrfGuard,
    title: Annotated[str, Form()] = "",
    starts_at: Annotated[str, Form()] = "",
    ends_at: Annotated[str, Form()] = "",
    kind: Annotated[str, Form()] = "",
    location: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    all_day: Annotated[str, Form()] = "",
) -> Any:
    course = await ownership.owned_course(session, user, course_id)
    starts = forms.parse_local_datetime(starts_at, "starts_at")
    ends = forms.parse_local_datetime(ends_at, "ends_at", required=False)
    assert starts is not None
    event_kind = EventKind(kind) if kind else None

    event = await events_service.create_event(
        session,
        course_id,
        title=title,
        starts_at=starts,
        kind=event_kind,
        ends_at=ends,
        all_day=forms.parse_bool(all_day),
        location=location,
        description=description,
    )
    if is_htmx(request):
        return _fragment(
            request, "partials/event_row.html", {"event": event, "course": course}, status=201
        )
    return _see_other(f"/courses/{course_id}?tab=events")


@router.patch("/events/{event_id}/status")
async def event_status_change(
    event_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    _: CsrfGuard,
    status_value: Annotated[str, Form(alias="status")] = EventStatus.DONE.value,
) -> Any:
    event = await ownership.owned_event(session, user, event_id)
    course = await ownership.owned_course(session, user, event.course_id)
    try:
        new_status = EventStatus(status_value)
    except ValueError as exc:
        raise ValidationError("Ervenytelen esemenyallapot.") from exc
    event = await events_service.update_event(session, event_id, status=new_status)
    return _fragment(request, "partials/event_row.html", {"event": event, "course": course})


@router.delete("/events/{event_id}")
async def event_delete(
    event_id: uuid.UUID, session: SessionDep, user: CurrentUser, _: CsrfGuard
) -> Response:
    await ownership.owned_event(session, user, event_id)
    await events_service.delete_event(session, event_id)
    return Response(status_code=200)


# --------------------------------------------------------------------------- #
#  Repo hivatkozasok (H10, H11)
# --------------------------------------------------------------------------- #
@router.post("/courses/{course_id}/repo-links")
async def repo_create(
    course_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    _: CsrfGuard,
    url: Annotated[str, Form()] = "",
    label: Annotated[str, Form()] = "",
) -> Any:
    course = await ownership.owned_course(session, user, course_id)
    repo = await repos_service.create_repo_link(session, course_id, url=url, label=label)
    await session.commit()
    await enqueue_repo_sync(repo.id)
    if is_htmx(request):
        return _fragment(
            request, "partials/repo_card.html", {"repo": repo, "course": course}, status=201
        )
    return _see_other(f"/courses/{course_id}?tab=repos")


@router.get("/courses/{course_id}/repos/{repo_id}/card")
async def repo_card(
    course_id: uuid.UUID,
    repo_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
) -> Any:
    """H11: a pollozott repo kartya - csak `pending`/`syncing` allapotban pollozik."""
    course = await ownership.owned_course(session, user, course_id)
    repo = await ownership.owned_repo_link(session, user, repo_id)
    return _fragment(request, "partials/repo_card.html", {"repo": repo, "course": course})


@router.post("/repo-links/{repo_id}/sync")
async def repo_sync_now(
    repo_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    _: CsrfGuard,
) -> Any:
    repo = await ownership.owned_repo_link(session, user, repo_id)
    course = await ownership.owned_course(session, user, repo.course_id)
    await session.commit()
    await enqueue_repo_sync(repo_id, manual=True)
    if is_htmx(request):
        return _fragment(request, "partials/repo_card.html", {"repo": repo, "course": course})
    return _see_other(f"/courses/{course.id}?tab=repos")


@router.delete("/repo-links/{repo_id}")
async def repo_delete(
    repo_id: uuid.UUID, session: SessionDep, user: CurrentUser, _: CsrfGuard
) -> Response:
    await ownership.owned_repo_link(session, user, repo_id)
    await repos_service.delete_repo_link(session, repo_id)
    return Response(status_code=200)


# --------------------------------------------------------------------------- #
#  Kereses (H9)
# --------------------------------------------------------------------------- #
@router.get("/search")
async def search_page(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    user: CurrentUser,
    q: Annotated[str, Query(max_length=200)] = "",
) -> Any:
    hits = await search_service.search_notes(session, user.id, q) if q else []
    results = [SearchHit(note=hit.note, course=hit.course, headline=hit.headline) for hit in hits]
    context = await base_context(request, session, settings, user, nav_active="search")
    context.update({"query": q, "results": results})
    return render(request, "search.html", context)


@router.get("/search/results")
async def search_results(
    request: Request, session: SessionDep, user: CurrentUser, q: Annotated[str, Query()] = ""
) -> Any:
    hits = await search_service.search_notes(session, user.id, q) if q else []
    results = [SearchHit(note=hit.note, course=hit.course, headline=hit.headline) for hit in hits]
    return _fragment(request, "partials/search_results.html", {"results": results, "query": q})


# --------------------------------------------------------------------------- #
#  Beallitasok es naplo
# --------------------------------------------------------------------------- #
def _ics_url(request: Request, user: User) -> str:
    return str(request.base_url).rstrip("/") + f"/calendar/{user.ics_feed_token}.ics"


@router.get("/settings")
async def settings_page(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    user: CurrentUser,
    created_token: Annotated[str | None, Query()] = None,
) -> Any:
    context = await base_context(request, session, settings, user, nav_active="settings")
    context.update(
        {
            "api_tokens": await tokens_service.list_tokens(session, user.id),
            "ics_url": _ics_url(request, user),
            "created_token": created_token,
            "failed_notes": await notes_service.list_failed(session),
        }
    )
    return render(request, "settings.html", context)


@router.post("/settings/tokens")
async def settings_create_token(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    _: CsrfGuard,
    name: Annotated[str, Form()] = "",
    scope: Annotated[str, Form()] = "read",
) -> Any:
    from app.models import TokenScope

    issued = await tokens_service.create_token(
        session,
        user.id,
        name=name or "API token",
        scope=TokenScope(scope) if scope in {"read", "write"} else TokenScope.READ,
    )
    await session.commit()
    # A nyers token egyszer, a kovetkezo oldalbetoltesben jelenik meg.
    return _see_other(f"/settings?created_token={issued.plaintext}")


@router.post("/settings/tokens/{token_id}/revoke")
async def settings_revoke_token(
    token_id: uuid.UUID, session: SessionDep, user: CurrentUser, _: CsrfGuard
) -> Any:
    record = await tokens_service.revoke_token(session, token_id)
    if record.user_id != user.id:
        raise NotFoundError("Nincs ilyen token.")
    return _see_other("/settings")


@router.post("/settings/ics/regenerate")
async def rotate_ics_token(session: SessionDep, user: CurrentUser, _: CsrfGuard) -> Any:
    """A feed tokenje cserelheto: a kiszivargott hivatkozas igy ervenytelenul."""
    from app.security import generate_token

    user.ics_feed_token = generate_token(24)
    await session.flush()
    log.info("ics_token_csere", user_id=str(user.id))
    return _see_other("/settings")


@router.post("/settings/backfill")
async def settings_backfill(session: SessionDep, user: CurrentUser, _: CsrfGuard) -> Any:
    """Kezi utanpotlas: az osszes hibas jegyzet ujra sorba allitasa.

    Ugyanazt a szolgaltatasfunkciot hivja, mint a napi `note.backfill` cron -
    igy a kezi es az automatikus helyreallitas nem tud eltero modon viselkedni.
    """
    requeued = 0
    for note in await notes_service.backfill_candidates(session):
        try:
            await notes_service.request_reprocess(session, note.id)
        except DomainError:
            continue
        requeued += 1
    await session.commit()
    for note in await notes_service.pending_notes(session):
        await enqueue_note_process(note.id)
    log.info("kezi_backfill", requeued=requeued, user_id=str(user.id))
    return _see_other("/settings#feldolgozasi-hibak")


@router.get("/jobs")
async def jobs_page(
    request: Request, session: SessionDep, settings: SettingsDep, user: CurrentUser
) -> Any:
    context = await base_context(request, session, settings, user, nav_active="jobs")
    context.update(
        {
            "runs": await jobs_service.recent_runs(session, limit=100),
            "counts": await jobs_service.status_counts(session),
        }
    )
    return render(request, "jobs.html", context)


# --------------------------------------------------------------------------- #
#  Egyeb
# --------------------------------------------------------------------------- #
@router.get("/healthz/ui")
async def ui_health() -> dict[str, str]:
    """A feluleti reteg onallo eletjele - a Compose healthcheck ezt hivja."""
    return {"status": "ok", "checked_at": dt.datetime.now(dt.UTC).isoformat()}
