"""REST: jegyzetek, repo hivatkozasok, kereses, tokenek, naplo, ICS feed."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile, status
from fastapi.responses import RedirectResponse

from app.api.schemas import (
    JobRunOut,
    MeOut,
    NoteOut,
    NoteUpdate,
    RepoLinkCreate,
    RepoLinkOut,
    SearchHitOut,
    StatusOut,
    TokenCreate,
    TokenCreatedOut,
    TokenOut,
)
from app.deps import CsrfGuard, CurrentUser, SessionDep, SettingsDep, WriteUser
from app.errors import GoneError, NotFoundError
from app.models import EventKind, NoteStatus, TokenScope
from app.observability import get_logger
from app.queue import enqueue_note_process, enqueue_repo_sync
from app.services import dashboard as dashboard_service
from app.services import ics as ics_service
from app.services import jobs as jobs_service
from app.services import notes as notes_service
from app.services import ownership
from app.services import repos as repos_service
from app.services import search as search_service
from app.services import tokens as tokens_service
from app.storage import get_storage

log = get_logger(__name__)
router = APIRouter()


# --------------------------------------------------------------------------- #
#  Jegyzetek
# --------------------------------------------------------------------------- #
@router.get("/courses/{course_id}/notes", response_model=list[NoteOut], tags=["jegyzet"])
async def list_notes(course_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> list[NoteOut]:
    await ownership.owned_course(session, user, course_id)
    notes = await notes_service.list_notes(session, course_id)
    return [NoteOut.from_note(note) for note in notes]


@router.post(
    "/courses/{course_id}/notes",
    response_model=NoteOut,
    status_code=status.HTTP_201_CREATED,
    tags=["jegyzet"],
    summary="Jegyzet feltoltese (aszinkron feldolgozassal)",
)
async def upload_note(
    course_id: uuid.UUID,
    session: SessionDep,
    settings: SettingsDep,
    user: WriteUser,
    _: CsrfGuard,
    file: Annotated[UploadFile, File(description="PDF, PNG vagy Markdown fajl")],
    title: Annotated[str | None, Form()] = None,
) -> NoteOut:
    """A keres csak rogziti a szandekot; a feldolgozas aszinkron tortenik.

    A valaszban a jegyzet `pending` allapotban van - a felulet pollozassal
    varja meg a `ready` allapotot (lasd a H6 interakciot).
    """
    await ownership.owned_course(session, user, course_id)
    data = await file.read()
    note = await notes_service.create_note(
        session,
        get_storage(settings),
        course_id,
        filename=file.filename or "jegyzet",
        declared_mime=file.content_type,
        data=data,
        max_bytes=settings.max_upload_bytes,
        title=title,
    )
    await session.commit()
    queued = await enqueue_note_process(note.id)
    log.info("jegyzet_sorba_allitva", note_id=str(note.id), queued=queued)
    return NoteOut.from_note(note)


@router.get("/notes/{note_id}", response_model=NoteOut, tags=["jegyzet"])
async def get_note(note_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> NoteOut:
    note = await ownership.owned_note(session, user, note_id)
    return NoteOut.from_note(note)


@router.patch("/notes/{note_id}", response_model=NoteOut, tags=["jegyzet"])
async def rename_note(
    note_id: uuid.UUID,
    payload: NoteUpdate,
    session: SessionDep,
    user: WriteUser,
    _: CsrfGuard,
) -> NoteOut:
    note = await ownership.owned_note(session, user, note_id)
    note.title = payload.title.strip()
    await session.flush()
    return NoteOut.from_note(note)


@router.get(
    "/notes/{note_id}/file",
    tags=["jegyzet"],
    summary="Letoltes (atiranyitas idoben korlatozott hivatkozasra)",
    status_code=status.HTTP_302_FOUND,
)
async def download_note(
    note_id: uuid.UUID, session: SessionDep, settings: SettingsDep, user: CurrentUser
) -> RedirectResponse:
    note = await ownership.owned_note(session, user, note_id)
    if note.processing_status is NoteStatus.QUARANTINED:
        raise GoneError("A fajl karantenba kerult, ezert nem tolthető le.")
    url = await get_storage(settings).presigned_url(note.storage_key)
    return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)


@router.get("/notes/{note_id}/preview", tags=["jegyzet"], status_code=302)
async def note_preview(
    note_id: uuid.UUID, session: SessionDep, settings: SettingsDep, user: CurrentUser
) -> RedirectResponse:
    note = await ownership.owned_note(session, user, note_id)
    if not note.preview_key or note.processing_status is NoteStatus.QUARANTINED:
        raise NotFoundError("Ehhez a jegyzethez nincs elonezet.")
    url = await get_storage(settings).presigned_url(note.preview_key)
    return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)


@router.post(
    "/notes/{note_id}/reprocess",
    response_model=NoteOut,
    tags=["jegyzet"],
    summary="Ujraprobalkozas (T8)",
)
async def reprocess_note(
    note_id: uuid.UUID, session: SessionDep, user: WriteUser, _: CsrfGuard
) -> NoteOut:
    await ownership.owned_note(session, user, note_id)
    note = await notes_service.request_reprocess(session, note_id)
    await session.commit()
    await enqueue_note_process(note_id)
    return NoteOut.from_note(note)


@router.delete("/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["jegyzet"])
async def delete_note(
    note_id: uuid.UUID, session: SessionDep, user: WriteUser, _: CsrfGuard
) -> None:
    await ownership.owned_note(session, user, note_id)
    await notes_service.delete_note(session, note_id)


@router.get("/materials/{material_id}/file", tags=["anyag"], status_code=302)
async def download_material(
    material_id: uuid.UUID, session: SessionDep, settings: SettingsDep, user: CurrentUser
) -> RedirectResponse:
    """Fajl tipusu oktatoi anyag letoltese idoben korlatozott hivatkozason."""
    material = await ownership.owned_material(session, user, material_id)
    if material.storage_key:
        url = await get_storage(settings).presigned_url(material.storage_key)
        return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)
    if material.url:
        return RedirectResponse(url=material.url, status_code=status.HTTP_302_FOUND)
    raise NotFoundError("Ehhez az anyaghoz nincs fajl.")


# --------------------------------------------------------------------------- #
#  Repo hivatkozasok
# --------------------------------------------------------------------------- #
@router.get("/courses/{course_id}/repo-links", response_model=list[RepoLinkOut], tags=["repo"])
async def list_repo_links(
    course_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> list[RepoLinkOut]:
    await ownership.owned_course(session, user, course_id)
    repos = await repos_service.list_repo_links(session, course_id)
    return [RepoLinkOut.from_repo(repo) for repo in repos]


@router.post(
    "/courses/{course_id}/repo-links",
    response_model=RepoLinkOut,
    status_code=status.HTTP_201_CREATED,
    tags=["repo"],
)
async def create_repo_link(
    course_id: uuid.UUID,
    payload: RepoLinkCreate,
    session: SessionDep,
    user: WriteUser,
    _: CsrfGuard,
) -> RepoLinkOut:
    await ownership.owned_course(session, user, course_id)
    repo = await repos_service.create_repo_link(
        session, course_id, url=payload.url, label=payload.label
    )
    await session.commit()
    await enqueue_repo_sync(repo.id)
    return RepoLinkOut.from_repo(repo)


@router.post(
    "/repo-links/{repo_id}/sync",
    response_model=RepoLinkOut,
    tags=["repo"],
    summary="Kezi szinkronizalas a GitHub API-rol",
)
async def sync_repo_link(
    repo_id: uuid.UUID, session: SessionDep, user: WriteUser, _: CsrfGuard
) -> RepoLinkOut:
    repo = await ownership.owned_repo_link(session, user, repo_id)
    await session.commit()
    await enqueue_repo_sync(repo_id, manual=True)
    return RepoLinkOut.from_repo(repo)


@router.delete("/repo-links/{repo_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["repo"])
async def delete_repo_link(
    repo_id: uuid.UUID, session: SessionDep, user: WriteUser, _: CsrfGuard
) -> None:
    await ownership.owned_repo_link(session, user, repo_id)
    await repos_service.delete_repo_link(session, repo_id)


# --------------------------------------------------------------------------- #
#  Kereses
# --------------------------------------------------------------------------- #
@router.get("/search", response_model=list[SearchHitOut], tags=["kereses"])
async def search(
    session: SessionDep,
    user: CurrentUser,
    q: Annotated[str, Query(min_length=2, max_length=200)],
) -> list[SearchHitOut]:
    hits = await search_service.search_notes(session, user.id, q)
    return [
        SearchHitOut(
            note_id=hit.note.id,
            course_id=hit.course.id,
            course_code=hit.course.code,
            note_title=hit.note.title,
            headline=hit.headline,
            rank=hit.rank,
        )
        for hit in hits
    ]


# --------------------------------------------------------------------------- #
#  Tokenek, allapot, naplo
# --------------------------------------------------------------------------- #
@router.get("/me", response_model=MeOut, tags=["fiok"])
async def me(request: Request, user: CurrentUser) -> MeOut:
    scope = getattr(request.state, "token_scope", TokenScope.WRITE)
    return MeOut(id=user.id, email=user.email, display_name=user.display_name, scope=scope)


@router.get("/status", response_model=StatusOut, tags=["fiok"])
async def status_summary(session: SessionDep, user: CurrentUser) -> StatusOut:
    state = await dashboard_service.system_status(session, user.id)
    return StatusOut(
        failed_notes=state.failed_notes,
        processing_notes=state.processing_notes,
        degraded_repos=state.degraded_repos,
        ok=state.ok,
    )


@router.get("/tokens", response_model=list[TokenOut], tags=["fiok"])
async def list_tokens(session: SessionDep, user: CurrentUser) -> list[TokenOut]:
    records = await tokens_service.list_tokens(session, user.id)
    return [TokenOut.model_validate(record) for record in records]


@router.post(
    "/tokens",
    response_model=TokenCreatedOut,
    status_code=status.HTTP_201_CREATED,
    tags=["fiok"],
    summary="Uj API token (a nyers ertek csak egyszer jelenik meg)",
)
async def create_token(
    payload: TokenCreate, session: SessionDep, user: WriteUser, _: CsrfGuard
) -> TokenCreatedOut:
    issued = await tokens_service.create_token(
        session,
        user.id,
        name=payload.name,
        scope=payload.scope,
        expires_in_days=payload.expires_in_days,
    )
    base = TokenOut.model_validate(issued.record)
    return TokenCreatedOut(**base.model_dump(), token=issued.plaintext)


@router.delete("/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["fiok"])
async def revoke_token(
    token_id: uuid.UUID, session: SessionDep, user: WriteUser, _: CsrfGuard
) -> None:
    record = await tokens_service.revoke_token(session, token_id)
    if record.user_id != user.id:
        raise NotFoundError("Nincs ilyen token.")


@router.get("/jobs", response_model=list[JobRunOut], tags=["naplo"])
async def list_job_runs(
    session: SessionDep,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    job_type: Annotated[str | None, Query(max_length=50)] = None,
) -> list[JobRunOut]:
    runs = await jobs_service.recent_runs(session, limit=limit, job_type=job_type)
    return [JobRunOut.model_validate(run) for run in runs]


# --------------------------------------------------------------------------- #
#  ICS feed - capability URL, kulon routerben (nincs session-auth)
# --------------------------------------------------------------------------- #
feed_router = APIRouter()


@feed_router.get(
    "/calendar/{token}.ics",
    tags=["naptar"],
    summary="ICS feed vizsgakkal es hataridokkel",
    response_class=Response,
)
async def calendar_feed(
    token: str,
    request: Request,
    session: SessionDep,
    kind: Annotated[list[EventKind] | None, Query()] = None,
) -> Response:
    """A token az utvonalban van, mert a naptarprogramok nem kuldenek fejlecet.

    Hibas tokenre 404 megy ures tortelekkel: a vegpont nem szivarogtat
    letezesi informaciot, es a keresoket `X-Robots-Tag` tiltja ki.
    """
    from sqlalchemy import select

    from app.models import User

    result = await session.execute(select(User).where(User.ics_feed_token == token))
    user = result.scalar_one_or_none()
    if user is None:
        return Response(status_code=404, headers={"X-Robots-Tag": "noindex"})

    rows = await ics_service.collect_events(session, user.id, kinds=kind)
    etag = ics_service.etag_for(rows)
    headers = {
        "ETag": etag,
        "Cache-Control": "private, max-age=900",
        "X-Robots-Tag": "noindex, nofollow",
        "Content-Disposition": 'inline; filename="unitrack.ics"',
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)

    return Response(
        content=ics_service.build_calendar(rows),
        media_type="text/calendar; charset=utf-8",
        headers=headers,
    )
