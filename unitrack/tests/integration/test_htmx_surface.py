"""A HTML/HTMX felulet integracios tesztjei.

Ket allitast bizonyitunk, amik a terv legfontosabb feluleti dontesei:

1. **A pollozas magat allitja le.** A jegyzetsor es a repo kartya csak nem
   vegallapotban tartalmaz `hx-trigger`-t. Ha ez elromlik, a bongeszo orokke
   kerdezgeti a szervert - ez a fajta hiba csendben nagy terhelest okoz, ezert
   gepi ellenorzes kell ra.
2. **Minden mukodik JavaScript nelkul.** A HTMX csak gyorsitas; ugyanaz az
   utvonal `Hx-Request` fejlec nelkul teljes oldalt vagy `303`-at ad.
"""

from __future__ import annotations

import re
from typing import Any

import httpx
import pytest

from tests.integration.conftest import make_pdf, make_png

pytestmark = pytest.mark.integration

POLL_MARKER = 'hx-trigger="every 2s"'
REPO_POLL_MARKER = 'hx-trigger="every 3s"'


def note_id_from(html: str) -> str:
    match = re.search(r'id="note-([0-9a-f-]{36})"', html)
    assert match, f"nincs jegyzetsor a valaszban: {html[:300]}"
    return match.group(1)


class TestOnmagatLeallitoPollozas:
    async def test_pending_allapotban_pollozik(
        self, client: httpx.AsyncClient, course_id: str, hx: dict[str, str]
    ) -> None:
        response = await client.post(
            f"/courses/{course_id}/notes",
            files={"file": ("a.pdf", make_pdf(), "application/pdf")},
            headers=hx,
        )
        assert response.status_code == 201
        assert 'data-status="pending"' in response.text
        assert POLL_MARKER in response.text
        assert "/notes/" in response.text

    @pytest.mark.parametrize(
        ("faults", "expected_status"),
        [
            ("", "ready"),
            ("note_preview_fail", "partial"),
        ],
    )
    async def test_vegallapotban_megall_a_pollozas(
        self,
        client: httpx.AsyncClient,
        course_id: str,
        hx: dict[str, str],
        run_job: Any,
        faults: str,
        expected_status: str,
    ) -> None:
        from app.worker.tasks import note_process

        created = await client.post(
            f"/courses/{course_id}/notes",
            files={"file": ("a.pdf", make_pdf(3), "application/pdf")},
            headers=hx,
        )
        note_id = note_id_from(created.text)
        await run_job(note_process, note_id, faults=faults)

        row = await client.get(f"/courses/{course_id}/notes/{note_id}/row", headers=hx)
        assert row.status_code == 200
        assert f'data-status="{expected_status}"' in row.text
        assert POLL_MARKER not in row.text, "a pollozas nem allt le vegallapotban"

    async def test_karanten_utan_sincs_pollozas(
        self, client: httpx.AsyncClient, course_id: str, hx: dict[str, str], run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        created = await client.post(
            f"/courses/{course_id}/notes",
            files={"file": ("hamis.pdf", make_png(), "application/pdf")},
            headers=hx,
        )
        note_id = note_id_from(created.text)
        await run_job(note_process, note_id)
        row = await client.get(f"/courses/{course_id}/notes/{note_id}/row", headers=hx)
        assert 'data-status="quarantined"' in row.text
        assert POLL_MARKER not in row.text

    async def test_ujraprobalkozas_visszakapcsolja_a_pollozast(
        self, client: httpx.AsyncClient, course_id: str, hx: dict[str, str], run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        created = await client.post(
            f"/courses/{course_id}/notes",
            files={"file": ("a.pdf", make_pdf(), "application/pdf")},
            headers=hx,
        )
        note_id = note_id_from(created.text)
        for _ in range(5):
            await run_job(note_process, note_id, faults="storage_down")

        row = await client.get(f"/courses/{course_id}/notes/{note_id}/row", headers=hx)
        assert 'data-status="failed"' in row.text
        assert POLL_MARKER not in row.text

        retried = await client.post(f"/notes/{note_id}/reprocess", headers=hx)
        assert retried.status_code == 200
        assert 'data-status="pending"' in retried.text
        assert POLL_MARKER in retried.text

    async def test_repo_kartya_pollozasa(
        self, client: httpx.AsyncClient, course_id: str, hx: dict[str, str], settings: Any
    ) -> None:
        created = await client.post(
            f"/courses/{course_id}/repo-links",
            data={"url": "https://github.com/pallets/flask"},
            headers=hx,
        )
        assert created.status_code == 201
        assert 'data-status="pending"' in created.text
        assert REPO_POLL_MARKER in created.text

        repo_id = re.search(r'id="repo-([0-9a-f-]{36})"', created.text).group(1)
        from app.config import Settings
        from app.worker import tasks

        faulty = Settings(
            fault_inject="github_500",
            database_url=settings.database_url,
            s3_endpoint_url=settings.s3_endpoint_url,
            s3_access_key=settings.s3_access_key.get_secret_value(),
            s3_secret_key=settings.s3_secret_key.get_secret_value(),
            s3_bucket=settings.s3_bucket,
            redis_url=settings.redis_url,
        )
        await tasks.repo_sync({"settings": faulty}, repo_id, True)

        card = await client.get(f"/courses/{course_id}/repos/{repo_id}/card", headers=hx)
        assert 'data-status="error"' in card.text
        assert REPO_POLL_MARKER not in card.text, "hibas allapotban nem kell pollozni"
        assert "A GitHub most nem el" in card.text


class TestJavaScriptNelkul:
    async def test_feltoltes_atiranyitassal_zarul(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        response = await client.post(
            f"/courses/{course_id}/notes",
            files={"file": ("a.pdf", make_pdf(), "application/pdf")},
        )
        assert response.status_code == 303
        assert response.headers["location"] == f"/courses/{course_id}?tab=notes"

    async def test_targyfelvetel_atiranyitassal_zarul(
        self, client: httpx.AsyncClient, semester_id: str
    ) -> None:
        response = await client.post(
            f"/semesters/{semester_id}/courses",
            data={"code": "X1", "title": "Targy", "credits": "3", "kind": "lecture"},
        )
        assert response.status_code == 303

    async def test_method_feluliras_torleshez(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        """A HTML urlap nem tud DELETE-et kuldeni - rejtett `_method` mezovel megy."""
        created = await client.post(
            f"/api/v1/courses/{course_id}/notes",
            files={"file": ("a.pdf", make_pdf(), "application/pdf")},
        )
        note_id = created.json()["id"]
        csrf = client.headers["X-CSRF-Token"]

        response = await client.post(f"/notes/{note_id}", data={"_method": "DELETE", "_csrf": csrf})
        assert response.status_code == 200
        assert (await client.get(f"/api/v1/notes/{note_id}")).status_code == 404

    async def test_method_feluliras_allapotvaltashoz(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        csrf = client.headers["X-CSRF-Token"]
        response = await client.post(
            f"/courses/{course_id}/edit",
            data={"_method": "PATCH", "status": "active", "_csrf": csrf},
        )
        assert response.status_code == 303
        assert (await client.get(f"/api/v1/courses/{course_id}")).json()["status"] == "active"

    async def test_ismeretlen_method_ertek_nem_hat(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        csrf = client.headers["X-CSRF-Token"]
        response = await client.post(
            f"/notes/{course_id}", data={"_method": "TORLES", "_csrf": csrf}
        )
        # POST marad, es nincs ilyen POST utvonal.
        assert response.status_code in (404, 405)


class TestOldalakEsFragmensek:
    @pytest.mark.parametrize("path", ["/", "/semesters", "/search", "/settings", "/jobs"])
    async def test_az_oldalak_betoltenek(self, client: httpx.AsyncClient, path: str) -> None:
        response = await client.get(path)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        assert "<!DOCTYPE html>" in response.text
        assert 'lang="hu"' in response.text

    @pytest.mark.parametrize("tab", ["notes", "materials", "events", "repos"])
    async def test_fulfragmensek(
        self, client: httpx.AsyncClient, course_id: str, hx: dict[str, str], tab: str
    ) -> None:
        response = await client.get(f"/courses/{course_id}/tab/{tab}", headers=hx)
        assert response.status_code == 200
        # A fragmens NEM teljes oldal.
        assert "<!DOCTYPE html>" not in response.text

    async def test_ismeretlen_ful_404(
        self, client: httpx.AsyncClient, course_id: str, hx: dict[str, str]
    ) -> None:
        assert (
            await client.get(f"/courses/{course_id}/tab/nincsilyen", headers=hx)
        ).status_code == 404

    async def test_kreditosszeg_oob_csereje(
        self, client: httpx.AsyncClient, semester_id: str, hx: dict[str, str]
    ) -> None:
        """A targyfelvetel egyszerre adja a sort es a frissitett kreditosszeget."""
        response = await client.post(
            f"/semesters/{semester_id}/courses",
            data={"code": "K1", "title": "Targy", "credits": "5", "kind": "lecture"},
            headers=hx,
        )
        assert response.status_code == 201
        assert "hx-swap-oob" in response.text
        assert 'data-testid="credit-total"' in response.text
        assert "5" in response.text

    async def test_utkozes_eseten_html_toredek_jon_nem_json(
        self, client: httpx.AsyncClient, semester_id: str, course_id: str, hx: dict[str, str]
    ) -> None:
        response = await client.post(
            f"/semesters/{semester_id}/courses",
            data={"code": "VIAUAC01", "title": "Utkozo", "credits": "2", "kind": "lecture"},
            headers=hx,
        )
        assert response.status_code == 409
        assert response.headers["content-type"].startswith("text/html")
        assert (
            'data-testid="flash"' in response.text or 'data-testid="course-form"' in response.text
        )

    async def test_rendszer_sav_fragmens(
        self, client: httpx.AsyncClient, hx: dict[str, str]
    ) -> None:
        response = await client.get("/fragments/system-banner", headers=hx)
        assert response.status_code == 200
        assert "<!DOCTYPE html>" not in response.text

    async def test_kereses_fragmens(self, client: httpx.AsyncClient, hx: dict[str, str]) -> None:
        response = await client.get("/search/results", params={"q": "nincsilyen"}, headers=hx)
        assert response.status_code == 200
        assert "<!DOCTYPE html>" not in response.text

    async def test_anyag_tipusvalto_fragmens(
        self, client: httpx.AsyncClient, course_id: str, hx: dict[str, str]
    ) -> None:
        for material_type in ("link", "video", "file"):
            response = await client.get(
                f"/courses/{course_id}/materials/fields",
                params={"type": material_type},
                headers=hx,
            )
            assert response.status_code == 200
            if material_type == "file":
                assert 'type="file"' in response.text
            else:
                assert 'name="url"' in response.text

    async def test_szemeszter_szuro_fragmens(
        self, client: httpx.AsyncClient, semester_id: str, course_id: str, hx: dict[str, str]
    ) -> None:
        response = await client.get(
            f"/semesters/{semester_id}", params={"kind": "lecture"}, headers=hx
        )
        assert response.status_code == 200
        assert "<!DOCTYPE html>" not in response.text
        assert "VIAUAC01" in response.text

    async def test_a_beallitasok_oldal_mutatja_az_ics_hivatkozast(
        self, client: httpx.AsyncClient, owner: Any
    ) -> None:
        response = await client.get("/settings")
        assert f"/calendar/{owner.ics_feed_token}.ics" in response.text

    async def test_a_token_nyers_erteke_egyszer_jelenik_meg(
        self, client: httpx.AsyncClient
    ) -> None:
        created = await client.post("/settings/tokens", data={"name": "UI token"})
        assert created.status_code == 303
        location = created.headers["location"]
        assert "created_token=ut_" in location
        raw_token = location.split("created_token=", 1)[1]
        assert len(raw_token) > 20

        page = await client.get(location)
        assert raw_token in page.text

        # Ujratoltesnel a nyers token mar nem jelenik meg - csak az elotag,
        # amibol a felhasznalo azonositja a sajat tokenjeit.
        reloaded = await client.get("/settings")
        assert raw_token not in reloaded.text
        assert raw_token[:8] in reloaded.text


class TestHozzaferes:
    async def test_mas_azonositoval_nem_lehet_turkalni(self, client: httpx.AsyncClient) -> None:
        """Nem letezo es nem sajat eroforras egyarant 404 - nincs letezesi szivargas."""
        unknown = "01999999-9999-7999-8999-999999999999"
        for path in (
            f"/api/v1/courses/{unknown}",
            f"/api/v1/notes/{unknown}",
            f"/api/v1/semesters/{unknown}",
            f"/courses/{unknown}",
        ):
            response = await client.get(path)
            assert response.status_code == 404, path

    async def test_kijelentkezes_utan_nincs_hozzaferes(self, client: httpx.AsyncClient) -> None:
        csrf = client.headers["X-CSRF-Token"]
        response = await client.post("/logout", data={"_csrf": csrf})
        assert response.status_code == 303
        client.cookies.clear()
        assert (await client.get("/")).status_code == 303
