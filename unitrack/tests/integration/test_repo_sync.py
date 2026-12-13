"""A kulso integracio (GitHub) es a degradalt mukodes integracios tesztjei.

A GitHub API-t `httpx.MockTransport` helyettesiti: igy a tesztek nem fugnek a
halozattol es nem fogyasztjak a valodi kerelmi kvotat, de **ugyanazon a
klienskodon** mennek at, amit a futo rendszer hasznal - a statuszkodok, a
fejlecek es az ujraprobalkozasi logika is valodi.

A legfontosabb invarians, amit itt bizonyitunk: **a cache-elt adat hibara soha
nem nullazodik** (01-es dok. 5.2), mert ez teszi lehetove az erdemi degradalt
megjelenitest.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.integration

REPO_URL = "https://github.com/pallets/flask"


def github_mock(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://api.github.com",
        timeout=5,
    )


def success_handler(*, etag: str = '"abc"', remaining: str = "4999") -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        headers = {"x-ratelimit-remaining": remaining, "etag": etag}
        path = request.url.path
        if path.endswith("/languages"):
            return httpx.Response(200, json={"Python": 18234, "HTML": 2210}, headers=headers)
        if "/commits" in path:
            return httpx.Response(
                200,
                json=[
                    {
                        "sha": "a" * 40,
                        "commit": {
                            "message": "Elso commit",
                            "committer": {"date": "2026-11-01T10:00:00Z"},
                        },
                    }
                ],
                headers=headers,
            )
        return httpx.Response(
            200,
            json={"default_branch": "main", "open_issues_count": 12},
            headers=headers,
        )

    return handler


class TestRepoLinkelés:
    async def test_linkelés_normalizalja_az_url_t(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        response = await client.post(
            f"/api/v1/courses/{course_id}/repo-links",
            json={"url": "github.com/Pallets/Flask.git", "label": "2. hazi"},
        )
        assert response.status_code == 201
        body = response.json()
        assert body["owner"] == "Pallets"
        assert body["repo"] == "Flask"
        assert body["html_url"] == "https://github.com/Pallets/Flask"
        assert body["sync_status"] == "pending"

    async def test_ugyanaz_a_repo_nem_linkelheto_ketszer(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        await client.post(f"/api/v1/courses/{course_id}/repo-links", json={"url": REPO_URL})
        response = await client.post(
            f"/api/v1/courses/{course_id}/repo-links",
            json={"url": "GITHUB.COM/PALLETS/FLASK"},
        )
        assert response.status_code == 409

    @pytest.mark.parametrize(
        "url", ["nem url", "https://gitlab.com/a/b", "https://github.com/csak-owner"]
    )
    async def test_ervenytelen_hivatkozas_422(
        self, client: httpx.AsyncClient, course_id: str, url: str
    ) -> None:
        response = await client.post(f"/api/v1/courses/{course_id}/repo-links", json={"url": url})
        assert response.status_code == 422


class TestSzinkron:
    async def test_sikeres_szinkron_kitolti_a_cache_t(
        self, client: httpx.AsyncClient, course_id: str, settings: Any, monkeypatch: Any
    ) -> None:
        from app.services import github as github_module
        from app.worker import tasks

        created = (
            await client.post(f"/api/v1/courses/{course_id}/repo-links", json={"url": REPO_URL})
        ).json()

        mock = github_mock(success_handler())
        monkeypatch.setattr(
            tasks,
            "GitHubClient",
            lambda *_args, **_kwargs: github_module.GitHubClient(settings, client=mock),
        )
        outcome = await tasks.repo_sync({"settings": settings}, created["id"], True)
        assert outcome == "ok"

        state = (await client.get(f"/api/v1/courses/{course_id}/repo-links")).json()[0]
        assert state["sync_status"] == "ok"
        assert state["default_branch"] == "main"
        assert state["open_issues_count"] == 12
        assert state["last_commit_sha"] == "a" * 40
        assert state["languages"] == {"Python": 18234, "HTML": 2210}
        assert state["last_synced_at"] is not None
        assert state["is_degraded"] is False

    @pytest.mark.parametrize(
        ("failure", "expected_status", "expected_outcome"),
        [
            ("server_error", "error", "error"),
            ("timeout", "error", "error"),
            ("rate_limit", "rate_limited", "rate_limited"),
        ],
    )
    async def test_a_cache_hibara_nem_nullazodik(
        self,
        client: httpx.AsyncClient,
        course_id: str,
        settings: Any,
        monkeypatch: Any,
        failure: str,
        expected_status: str,
        expected_outcome: str,
    ) -> None:
        """Ez a projekt legfontosabb degradacios invariansa.

        A hibat a mock **valodi HTTP valaszkent** adja (500 / idotullepes /
        403 kimerult kvotaval), nem hibainjektalassal - igy a kliens
        statuszkod-kezelese is tesztelve van, nem csak a rovidites.
        """
        from app.services import github as github_module
        from app.worker import tasks

        created = (
            await client.post(f"/api/v1/courses/{course_id}/repo-links", json={"url": REPO_URL})
        ).json()

        # 1. sikeres szinkron: van mit elveszteni
        mock = github_mock(success_handler())
        monkeypatch.setattr(
            tasks,
            "GitHubClient",
            lambda *_a, **_k: github_module.GitHubClient(settings, client=mock),
        )
        await tasks.repo_sync({"settings": settings}, created["id"], True)
        before = (await client.get(f"/api/v1/courses/{course_id}/repo-links")).json()[0]
        assert before["last_commit_sha"] == "a" * 40

        # 2. a kulso szolgaltatas kiesik
        def failing(request: httpx.Request) -> httpx.Response:
            if failure == "timeout":
                raise httpx.TimeoutException("a GitHub nem valaszolt", request=request)
            if failure == "rate_limit":
                return httpx.Response(
                    403,
                    json={"message": "API rate limit exceeded"},
                    headers={
                        "x-ratelimit-remaining": "0",
                        "x-ratelimit-reset": str(
                            int((dt.datetime.now(dt.UTC) + dt.timedelta(minutes=30)).timestamp())
                        ),
                    },
                )
            return httpx.Response(502, text="Bad Gateway")

        broken = github_mock(failing)
        monkeypatch.setattr(
            tasks,
            "GitHubClient",
            lambda *_a, **_k: github_module.GitHubClient(settings, client=broken),
        )
        outcome = await tasks.repo_sync({"settings": settings}, created["id"], True)
        assert outcome == expected_outcome

        after = (await client.get(f"/api/v1/courses/{course_id}/repo-links")).json()[0]
        assert after["sync_status"] == expected_status
        assert after["is_degraded"] is True
        # A lenyeg: a korabbi adat megmaradt.
        assert after["last_commit_sha"] == before["last_commit_sha"]
        assert after["open_issues_count"] == before["open_issues_count"]
        assert after["last_synced_at"] == before["last_synced_at"]

    async def test_a_rate_limit_a_jelzett_resetig_var(
        self, client: httpx.AsyncClient, course_id: str, settings: Any, monkeypatch: Any
    ) -> None:
        """A kvota kimerulesekor nem porgetunk: a GitHub jelzett idejeig varunk."""
        from app.db import get_session_factory
        from app.services import github as github_module
        from app.services import repos as repos_service
        from app.worker import tasks

        created = (
            await client.post(f"/api/v1/courses/{course_id}/repo-links", json={"url": REPO_URL})
        ).json()
        reset_at = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=45)
        mock = github_mock(
            lambda request: httpx.Response(
                429,
                json={"message": "too many requests"},
                headers={
                    "x-ratelimit-remaining": "0",
                    "x-ratelimit-reset": str(int(reset_at.timestamp())),
                },
            )
        )
        monkeypatch.setattr(
            tasks,
            "GitHubClient",
            lambda *_a, **_k: github_module.GitHubClient(settings, client=mock),
        )
        assert await tasks.repo_sync({"settings": settings}, created["id"], True) == "rate_limited"

        factory = get_session_factory(settings)
        async with factory() as session:
            repo = await repos_service.get_repo_link(session, created["id"])
            assert repo.next_sync_after is not None
            # A jelzett reset utan, egy perc raadassal.
            assert repo.next_sync_after > reset_at
            assert repo.next_sync_after < reset_at + dt.timedelta(minutes=2)

    async def test_a_hibainjektalas_kapcsolo_mukodik(
        self, client: httpx.AsyncClient, course_id: str, settings: Any
    ) -> None:
        """A chaos-tesztek erre a kapcsolora epulnek, ezert kulon teszteljuk."""
        from app.config import Settings
        from app.worker import tasks

        created = (
            await client.post(f"/api/v1/courses/{course_id}/repo-links", json={"url": REPO_URL})
        ).json()
        faulty = Settings(
            fault_inject="github_500",
            database_url=settings.database_url,
            s3_endpoint_url=settings.s3_endpoint_url,
            s3_access_key=settings.s3_access_key.get_secret_value(),
            s3_secret_key=settings.s3_secret_key.get_secret_value(),
            s3_bucket=settings.s3_bucket,
            redis_url=settings.redis_url,
        )
        assert await tasks.repo_sync({"settings": faulty}, created["id"], True) == "error"

    async def test_nem_letezo_repo_nem_porgeti_az_ujraprobalkozast(
        self, client: httpx.AsyncClient, course_id: str, settings: Any, monkeypatch: Any
    ) -> None:
        from app.db import get_session_factory
        from app.services import github as github_module
        from app.services import repos as repos_service
        from app.worker import tasks

        created = (
            await client.post(f"/api/v1/courses/{course_id}/repo-links", json={"url": REPO_URL})
        ).json()

        mock = github_mock(lambda request: httpx.Response(404, json={"message": "Not Found"}))
        monkeypatch.setattr(
            tasks,
            "GitHubClient",
            lambda *_a, **_k: github_module.GitHubClient(settings, client=mock),
        )
        assert await tasks.repo_sync({"settings": settings}, created["id"], True) == "not_found"

        factory = get_session_factory(settings)
        async with factory() as session:
            repo = await repos_service.get_repo_link(session, created["id"])
            assert repo.sync_status.value == "not_found"
            # 24 ora a kovetkezo probalkozasig - nem terheljuk a kulso API-t.
            assert repo.next_sync_after is not None
            assert repo.next_sync_after > dt.datetime.now(dt.UTC) + dt.timedelta(hours=23)

    async def test_304_eseten_a_cache_ervenyes_marad(
        self, client: httpx.AsyncClient, course_id: str, settings: Any, monkeypatch: Any
    ) -> None:
        """A feltételes keres nem fogyaszt kvotat es nem ir felul semmit."""
        from app.services import github as github_module
        from app.worker import tasks

        created = (
            await client.post(f"/api/v1/courses/{course_id}/repo-links", json={"url": REPO_URL})
        ).json()
        mock = github_mock(success_handler(etag='"v1"'))
        monkeypatch.setattr(
            tasks,
            "GitHubClient",
            lambda *_a, **_k: github_module.GitHubClient(settings, client=mock),
        )
        await tasks.repo_sync({"settings": settings}, created["id"], True)

        not_modified = github_mock(lambda request: httpx.Response(304))
        monkeypatch.setattr(
            tasks,
            "GitHubClient",
            lambda *_a, **_k: github_module.GitHubClient(settings, client=not_modified),
        )
        assert await tasks.repo_sync({"settings": settings}, created["id"], True) == "not_modified"
        state = (await client.get(f"/api/v1/courses/{course_id}/repo-links")).json()[0]
        assert state["sync_status"] == "ok"
        assert state["last_commit_sha"] == "a" * 40

    async def test_az_elavulas_jelzese(
        self, client: httpx.AsyncClient, course_id: str, settings: Any, monkeypatch: Any
    ) -> None:
        from app.db import get_session_factory
        from app.services import github as github_module
        from app.services import repos as repos_service
        from app.worker import tasks

        created = (
            await client.post(f"/api/v1/courses/{course_id}/repo-links", json={"url": REPO_URL})
        ).json()
        mock = github_mock(success_handler())
        monkeypatch.setattr(
            tasks,
            "GitHubClient",
            lambda *_a, **_k: github_module.GitHubClient(settings, client=mock),
        )
        await tasks.repo_sync({"settings": settings}, created["id"], True)

        factory = get_session_factory(settings)
        async with factory() as session:
            repo = await repos_service.get_repo_link(session, created["id"])
            repo.last_synced_at = dt.datetime.now(dt.UTC) - dt.timedelta(days=2)
            await session.commit()

        async with factory() as session:
            stale = await repos_service.mark_stale(session)
            await session.commit()
        assert len(stale) == 1

        state = (await client.get(f"/api/v1/courses/{course_id}/repo-links")).json()[0]
        assert state["sync_status"] == "stale"
        assert state["is_degraded"] is True
        assert state["last_commit_sha"] == "a" * 40

    async def test_a_degradalt_repo_megjelenik_a_rendszerallapotban(
        self, client: httpx.AsyncClient, course_id: str, settings: Any
    ) -> None:
        from app.config import Settings
        from app.worker import tasks

        created = (
            await client.post(f"/api/v1/courses/{course_id}/repo-links", json={"url": REPO_URL})
        ).json()
        faulty = Settings(
            fault_inject="github_500",
            database_url=settings.database_url,
            s3_endpoint_url=settings.s3_endpoint_url,
            s3_access_key=settings.s3_access_key.get_secret_value(),
            s3_secret_key=settings.s3_secret_key.get_secret_value(),
            s3_bucket=settings.s3_bucket,
            redis_url=settings.redis_url,
        )
        await tasks.repo_sync({"settings": faulty}, created["id"], True)

        status = (await client.get("/api/v1/status")).json()
        assert status["degraded_repos"] == 1
        assert status["ok"] is False
