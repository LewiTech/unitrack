"""Repo-hivatkozasok es a kulso szinkron allapotgepe (R1-R9).

A legfontosabb invarians: **a cache-mezok hibara soha nem nullazodnak**.
Ezert tud a felulet degradalt allapotban is erdemi adatot mutatni
("legutobbi adat: 2 napja"), ahelyett hogy hibat vagy ures kartyat adna.
Csak egy ujabb sikeres szinkron irja felul oket.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import savepoint
from app.errors import ConflictError, NotFoundError, ValidationError
from app.models import Course, RepoLink, RepoProvider, RepoSyncStatus
from app.observability import degraded_mode, get_logger, pending_items
from app.services.github import RepoRef, RepoSnapshot, parse_repo_reference

log = get_logger(__name__)

SYNC_INTERVAL = dt.timedelta(hours=6)
STALE_AFTER = dt.timedelta(hours=24)
NOT_FOUND_RETRY = dt.timedelta(hours=24)
ERROR_BACKOFF = (
    dt.timedelta(minutes=1),
    dt.timedelta(minutes=5),
    dt.timedelta(minutes=20),
    dt.timedelta(hours=1),
    dt.timedelta(hours=6),
)
LEASE = dt.timedelta(minutes=5)


def error_backoff(attempt: int) -> dt.timedelta:
    index = min(max(attempt, 1), len(ERROR_BACKOFF)) - 1
    return ERROR_BACKOFF[index]


async def get_repo_link(session: AsyncSession, repo_id: uuid.UUID) -> RepoLink:
    repo = await session.get(RepoLink, repo_id)
    if repo is None:
        raise NotFoundError("Nincs ilyen repo hivatkozas.")
    return repo


async def list_repo_links(session: AsyncSession, course_id: uuid.UUID) -> list[RepoLink]:
    result = await session.execute(
        select(RepoLink).where(RepoLink.course_id == course_id).order_by(RepoLink.created_at)
    )
    return list(result.scalars())


# --------------------------------------------------------------------------- #
#  R1: letrehozas
# --------------------------------------------------------------------------- #
async def create_repo_link(
    session: AsyncSession,
    course_id: uuid.UUID,
    *,
    url: str,
    label: str | None = None,
) -> RepoLink:
    course = await session.get(Course, course_id)
    if course is None:
        raise NotFoundError("Nincs ilyen targy.")
    try:
        ref = parse_repo_reference(url)
    except ValueError as exc:
        raise ValidationError(
            "Add meg a repo cimet GitHub hivatkozasként (pl. https://github.com/nev/repo).",
            field_errors={"url": "Nem ismerheto fel GitHub repo."},
        ) from exc

    # Eloellenorzes - lasd a semesters.py-ban reszletezett indoklast.
    duplicate = (
        await session.execute(
            select(RepoLink.id).where(
                RepoLink.course_id == course_id,
                RepoLink.provider == RepoProvider.GITHUB,
                func.lower(RepoLink.owner) == ref.owner.lower(),
                func.lower(RepoLink.repo) == ref.repo.lower(),
            )
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        raise ConflictError(
            f"A {ref.slug} repo mar szerepel ennel a targynal.",
            field_errors={"url": "Ez a repo mar linkelve van."},
        )

    repo = RepoLink(
        course_id=course_id,
        provider=RepoProvider.GITHUB,
        owner=ref.owner,
        repo=ref.repo,
        html_url=ref.html_url,
        label=(label or "").strip() or None,
        sync_status=RepoSyncStatus.PENDING,
        next_sync_after=dt.datetime.now(dt.UTC),
    )
    session.add(repo)
    try:
        async with savepoint(session):
            await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(
            f"A {ref.slug} repo mar szerepel ennel a targynal.",
            field_errors={"url": "Ez a repo mar linkelve van."},
        ) from exc
    return repo


async def delete_repo_link(session: AsyncSession, repo_id: uuid.UUID) -> None:
    repo = await get_repo_link(session, repo_id)
    await session.delete(repo)
    await session.flush()


def repo_ref(repo: RepoLink) -> RepoRef:
    return RepoRef(owner=repo.owner, repo=repo.repo)


# --------------------------------------------------------------------------- #
#  R2 / R8: munkafelvetel
# --------------------------------------------------------------------------- #
async def claim_for_sync(
    session: AsyncSession,
    repo_id: uuid.UUID,
    *,
    manual: bool = False,
    now: dt.datetime | None = None,
) -> RepoLink | None:
    """Atveszi a szinkronizalast, ha szabad. `None`, ha mar fut vagy nem idoszeru."""
    reference = now or dt.datetime.now(dt.UTC)
    result = await session.execute(
        select(RepoLink).where(RepoLink.id == repo_id).with_for_update(skip_locked=True)
    )
    repo = result.scalar_one_or_none()
    if repo is None:
        return None
    if repo.sync_status is RepoSyncStatus.SYNCING and _lease_valid(repo, reference):
        return None
    if not manual and repo.next_sync_after and repo.next_sync_after > reference:
        return None

    repo.sync_status = RepoSyncStatus.SYNCING
    repo.sync_attempts += 1
    repo.last_attempt_at = reference
    repo.next_sync_after = reference + LEASE
    await session.flush()
    return repo


def _lease_valid(repo: RepoLink, reference: dt.datetime) -> bool:
    return repo.next_sync_after is not None and repo.next_sync_after > reference


# --------------------------------------------------------------------------- #
#  R3: siker
# --------------------------------------------------------------------------- #
async def apply_success(
    session: AsyncSession,
    repo: RepoLink,
    snapshot: RepoSnapshot | None,
    *,
    now: dt.datetime | None = None,
) -> RepoLink:
    """R3. `snapshot=None` a 304-es valaszt jelenti: a cache ervenyes."""
    reference = now or dt.datetime.now(dt.UTC)
    if snapshot is not None:
        repo.default_branch = snapshot.default_branch or repo.default_branch
        repo.open_issues_count = (
            snapshot.open_issues_count
            if snapshot.open_issues_count is not None
            else repo.open_issues_count
        )
        repo.last_commit_sha = snapshot.last_commit_sha or repo.last_commit_sha
        repo.last_commit_message = snapshot.last_commit_message or repo.last_commit_message
        repo.last_commit_at = snapshot.last_commit_at or repo.last_commit_at
        if snapshot.languages:
            repo.languages = snapshot.languages
        if snapshot.etag:
            repo.http_etag = snapshot.etag

    repo.sync_status = RepoSyncStatus.OK
    repo.last_synced_at = reference
    repo.sync_attempts = 0
    repo.last_error_code = None
    repo.next_sync_after = reference + SYNC_INTERVAL
    await session.flush()
    degraded_mode.labels(service="github").set(0)
    return repo


# --------------------------------------------------------------------------- #
#  R4-R6: hibaagak - a cache megmarad
# --------------------------------------------------------------------------- #
async def apply_rate_limited(
    session: AsyncSession,
    repo: RepoLink,
    *,
    reset_at: dt.datetime | None = None,
    now: dt.datetime | None = None,
) -> RepoLink:
    reference = now or dt.datetime.now(dt.UTC)
    repo.sync_status = RepoSyncStatus.RATE_LIMITED
    repo.last_error_code = "rate_limited"
    repo.next_sync_after = (reset_at or reference + dt.timedelta(minutes=15)) + dt.timedelta(
        seconds=60
    )
    await session.flush()
    degraded_mode.labels(service="github").set(1)
    log.warning(
        "repo_szinkron_rate_limit",
        repo=f"{repo.owner}/{repo.repo}",
        next_sync_after=repo.next_sync_after.isoformat(),
    )
    return repo


async def apply_error(
    session: AsyncSession,
    repo: RepoLink,
    *,
    error_code: str,
    now: dt.datetime | None = None,
) -> RepoLink:
    reference = now or dt.datetime.now(dt.UTC)
    repo.sync_status = RepoSyncStatus.ERROR
    repo.last_error_code = error_code[:50]
    repo.next_sync_after = reference + error_backoff(repo.sync_attempts)
    await session.flush()
    degraded_mode.labels(service="github").set(1)
    log.warning(
        "repo_szinkron_hiba",
        repo=f"{repo.owner}/{repo.repo}",
        error_code=error_code,
        attempt=repo.sync_attempts,
        megjegyzes="a korabbi adat megmarad, a felulet degradalt allapotot jelez",
    )
    return repo


async def apply_not_found(
    session: AsyncSession, repo: RepoLink, *, now: dt.datetime | None = None
) -> RepoLink:
    reference = now or dt.datetime.now(dt.UTC)
    repo.sync_status = RepoSyncStatus.NOT_FOUND
    repo.last_error_code = "not_found"
    repo.next_sync_after = reference + NOT_FOUND_RETRY
    await session.flush()
    return repo


# --------------------------------------------------------------------------- #
#  R7: elavulas jelzese
# --------------------------------------------------------------------------- #
async def mark_stale(session: AsyncSession, *, now: dt.datetime | None = None) -> list[RepoLink]:
    reference = now or dt.datetime.now(dt.UTC)
    result = await session.execute(
        select(RepoLink).where(
            RepoLink.sync_status == RepoSyncStatus.OK,
            RepoLink.last_synced_at.is_not(None),
            RepoLink.last_synced_at < reference - STALE_AFTER,
        )
    )
    repos = list(result.scalars())
    for repo in repos:
        repo.sync_status = RepoSyncStatus.STALE
    await session.flush()
    return repos


# --------------------------------------------------------------------------- #
#  R9: lease visszaallitas
# --------------------------------------------------------------------------- #
async def reap_stuck_syncs(
    session: AsyncSession, *, now: dt.datetime | None = None
) -> list[RepoLink]:
    reference = now or dt.datetime.now(dt.UTC)
    result = await session.execute(
        select(RepoLink).where(
            RepoLink.sync_status == RepoSyncStatus.SYNCING,
            RepoLink.next_sync_after.is_not(None),
            RepoLink.next_sync_after < reference,
        )
    )
    repos = list(result.scalars())
    for repo in repos:
        repo.sync_status = RepoSyncStatus.PENDING
        repo.next_sync_after = reference
    await session.flush()
    return repos


async def due_for_sync(
    session: AsyncSession, *, now: dt.datetime | None = None, limit: int = 50
) -> list[RepoLink]:
    reference = now or dt.datetime.now(dt.UTC)
    result = await session.execute(
        select(RepoLink)
        .where(
            RepoLink.sync_status != RepoSyncStatus.SYNCING,
            (RepoLink.next_sync_after.is_(None)) | (RepoLink.next_sync_after <= reference),
        )
        .order_by(RepoLink.next_sync_after.nulls_first())
        .limit(limit)
    )
    return list(result.scalars())


async def count_degraded(session: AsyncSession) -> int:
    degraded = [status for status in RepoSyncStatus if status.is_degraded]
    result = await session.execute(
        select(func.count(RepoLink.id)).where(RepoLink.sync_status.in_(degraded))
    )
    count = int(result.scalar_one())
    pending_items.labels(kind="repo_link", status="degraded").set(count)
    return count
