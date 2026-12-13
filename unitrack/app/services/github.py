"""GitHub API kliens.

Ez a rendszer egyetlen kulso integracioja, es szandekosan ugy van megirva,
hogy a **kieses normalis mukodesi allapot** legyen, ne kivetel:

* feltetelesen ker (`If-None-Match`), igy a 304 nem fogyaszt keresi kvotat,
* a rate limit fejleceket kiolvassa, es a kovetkezo probalkozast a jelzett
  reset utanra teszi,
* minden kimenet metrikaba kerul (`unitrack_external_requests_total`),
* a `UNITRACK_FAULT_INJECT` kapcsoloval a hibak determinisztikusan
  eloallithatok - igy a helyreallitasi bizonyitek nem a veletlenen alapul.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import Settings, get_settings
from app.observability import (
    external_rate_limit_remaining,
    external_request_duration_seconds,
    external_requests_total,
    get_logger,
)

log = get_logger(__name__)
SERVICE = "github"

# A sema es a hosztnev nem kis-nagybetu erzekeny (RFC 3986), a tulajdonos es a
# repo neve viszont az - ezert csak a hoszt-reszt vizsgaljuk `IGNORECASE`-szel.
_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)
_SLUG_RE = re.compile(r"^(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+?)(?:\.git)?$")


class GitHubError(Exception):
    """A kliens altal jelzett, vart hibaosztalyok ose."""

    code = "github_error"
    retryable = True


class GitHubNotFound(GitHubError):
    code = "not_found"
    retryable = False


class GitHubRateLimited(GitHubError):
    code = "rate_limited"
    retryable = True

    def __init__(self, reset_at: dt.datetime | None = None) -> None:
        super().__init__("A GitHub kerelmi limit kimerult.")
        self.reset_at = reset_at


class GitHubUnavailable(GitHubError):
    code = "unavailable"
    retryable = True


class GitHubNotModified(Exception):
    """304: a cache-elt adat ervenyes, nincs mit frissiteni."""


@dataclass(frozen=True, slots=True)
class RepoRef:
    owner: str
    repo: str

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.repo}"

    @property
    def html_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.repo}"


@dataclass(slots=True)
class RepoSnapshot:
    """Egy sikeres szinkron eredmenye."""

    default_branch: str | None = None
    open_issues_count: int | None = None
    last_commit_sha: str | None = None
    last_commit_message: str | None = None
    last_commit_at: dt.datetime | None = None
    languages: dict[str, int] = field(default_factory=dict)
    etag: str | None = None


def parse_repo_reference(value: str) -> RepoRef:
    """URL vagy `owner/repo` alak elfogadasa, normalizalt kimenettel."""
    cleaned = (value or "").strip()
    match = _URL_RE.match(cleaned) or _SLUG_RE.match(cleaned)
    if match is None:
        raise ValueError("Nem ismerheto fel GitHub repo hivatkozas.")
    return RepoRef(owner=match.group("owner"), repo=match.group("repo"))


def _parse_reset(headers: httpx.Headers) -> dt.datetime | None:
    raw = headers.get("x-ratelimit-reset")
    if not raw:
        return None
    try:
        return dt.datetime.fromtimestamp(int(raw), tz=dt.UTC)
    except (TypeError, ValueError):
        return None


def _record_remaining(headers: httpx.Headers) -> None:
    raw = headers.get("x-ratelimit-remaining")
    if raw is None:
        return
    with contextlib.suppress(ValueError):
        external_rate_limit_remaining.labels(service=SERVICE).set(int(raw))


class GitHubClient:
    """Minimalis, celzott kliens - nem altalanos SDK."""

    def __init__(
        self, settings: Settings | None = None, client: httpx.AsyncClient | None = None
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client
        self._owns_client = client is None

    async def __aenter__(self) -> GitHubClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self._settings.github_api_url,
                timeout=self._settings.github_timeout_seconds,
                headers=self._headers(),
                follow_redirects=True,
            )
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": f"unitrack/{self._settings.release}",
        }
        token = self._settings.github_token.get_secret_value()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _check_faults(self) -> None:
        """A chaos-tesztek determinisztikus hibai."""
        if self._settings.fault_active("github_rate_limit"):
            external_requests_total.labels(service=SERVICE, outcome="rate_limited").inc()
            raise GitHubRateLimited(dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5))
        if self._settings.fault_active("github_500"):
            external_requests_total.labels(service=SERVICE, outcome="server_error").inc()
            raise GitHubUnavailable("Injektalt GitHub 500 hiba.")
        if self._settings.fault_active("github_timeout"):
            external_requests_total.labels(service=SERVICE, outcome="timeout").inc()
            raise GitHubUnavailable("Injektalt GitHub idotullepes.")

    async def _get(self, path: str, *, etag: str | None = None) -> httpx.Response:
        assert self._client is not None, "a klienst `async with` blokkban kell hasznalni"
        headers = {"If-None-Match": etag} if etag else {}
        started = time.perf_counter()
        try:
            response = await self._client.get(path, headers=headers)
        except httpx.TimeoutException as exc:
            external_requests_total.labels(service=SERVICE, outcome="timeout").inc()
            raise GitHubUnavailable("A GitHub nem valaszolt idoben.") from exc
        except httpx.HTTPError as exc:
            external_requests_total.labels(service=SERVICE, outcome="network_error").inc()
            raise GitHubUnavailable(f"Halozati hiba: {exc}") from exc
        finally:
            external_request_duration_seconds.labels(service=SERVICE).observe(
                time.perf_counter() - started
            )

        _record_remaining(response.headers)

        if response.status_code == 304:
            external_requests_total.labels(service=SERVICE, outcome="not_modified").inc()
            raise GitHubNotModified
        if response.status_code in (403, 429):
            remaining = response.headers.get("x-ratelimit-remaining")
            if remaining == "0" or response.status_code == 429:
                external_requests_total.labels(service=SERVICE, outcome="rate_limited").inc()
                raise GitHubRateLimited(_parse_reset(response.headers))
            external_requests_total.labels(service=SERVICE, outcome="forbidden").inc()
            raise GitHubNotFound("A repo nem elerheto a megadott jogosultsaggal.")
        if response.status_code in (404, 410):
            external_requests_total.labels(service=SERVICE, outcome="not_found").inc()
            raise GitHubNotFound("Nincs ilyen repo, vagy privat es nincs hozzaferes.")
        if response.status_code >= 500:
            external_requests_total.labels(service=SERVICE, outcome="server_error").inc()
            raise GitHubUnavailable(f"A GitHub {response.status_code} hibat adott.")
        if response.status_code >= 400:
            external_requests_total.labels(service=SERVICE, outcome="client_error").inc()
            raise GitHubError(f"Varatlan valasz: {response.status_code}")

        external_requests_total.labels(service=SERVICE, outcome="success").inc()
        return response

    async def fetch_snapshot(self, ref: RepoRef, *, etag: str | None = None) -> RepoSnapshot:
        """A repo metaadatai. `GitHubNotModified`, ha a cache ervenyes."""
        self._check_faults()

        repo_response = await self._get(f"/repos/{ref.slug}", etag=etag)
        repo_data: dict[str, Any] = repo_response.json()

        snapshot = RepoSnapshot(
            default_branch=repo_data.get("default_branch"),
            open_issues_count=repo_data.get("open_issues_count"),
            etag=repo_response.headers.get("etag"),
        )

        # A commit es a nyelvek masodlagosak: ha ezek buknak, a fo adat megmarad.
        try:
            commits = (await self._get(f"/repos/{ref.slug}/commits?per_page=1")).json()
            if isinstance(commits, list) and commits:
                head = commits[0]
                commit = head.get("commit", {})
                snapshot.last_commit_sha = head.get("sha")
                snapshot.last_commit_message = (commit.get("message") or "")[:200] or None
                snapshot.last_commit_at = _parse_iso((commit.get("committer") or {}).get("date"))
        except (GitHubError, GitHubNotModified, ValueError) as exc:
            log.info("repo_commit_reszadat_kimaradt", repo=ref.slug, error=str(exc))

        try:
            languages = (await self._get(f"/repos/{ref.slug}/languages")).json()
            if isinstance(languages, dict):
                snapshot.languages = {str(key): int(value) for key, value in languages.items()}
        except (GitHubError, GitHubNotModified, ValueError) as exc:
            log.info("repo_nyelv_reszadat_kimaradt", repo=ref.slug, error=str(exc))

        return snapshot


def _parse_iso(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
