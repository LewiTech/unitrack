"""ICS naptarfeed es full-text kereses integracios tesztjei.

Az ICS feed a rendszer masodik kulso integracios pontja: a hallgato sajat
naptarprogramja iratkozik fel ra. Itt a kritikus pontok a **capability URL**
biztonsaga, a stabil `UID` (nehogy duplikaljon az esemeny) es a feltételes
keres (`ETag` / 304).
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import httpx
import pytest

from tests.integration.conftest import make_markdown

pytestmark = pytest.mark.integration


async def create_event(
    client: httpx.AsyncClient, course_id: str, title: str, days: int = 10, **extra: Any
) -> dict[str, Any]:
    starts = dt.datetime.now(dt.UTC) + dt.timedelta(days=days)
    payload = {"title": title, "starts_at": starts.isoformat(), **extra}
    response = await client.post(f"/api/v1/courses/{course_id}/events", json=payload)
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


class TestEsemenyek:
    async def test_eloadashoz_vizsga_az_alapertelmezes(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        event = await create_event(client, course_id, "1. ZH")
        assert event["kind"] == "exam"

    async def test_gyakorlathoz_beadasi_hatarido_az_alapertelmezes(
        self, client: httpx.AsyncClient, semester_id: str
    ) -> None:
        practice = (
            await client.post(
                f"/api/v1/semesters/{semester_id}/courses",
                json={"code": "GY1", "title": "Gyakorlat", "credits": 2, "kind": "practice"},
            )
        ).json()
        event = await create_event(client, practice["id"], "Hazi 2")
        assert event["kind"] == "assignment_due"

    async def test_az_alapertelmezes_felulirhato(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        event = await create_event(client, course_id, "Konzultacio", kind="consultation")
        assert event["kind"] == "consultation"

    async def test_a_veg_nem_lehet_a_kezdes_elott(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        starts = dt.datetime.now(dt.UTC) + dt.timedelta(days=5)
        response = await client.post(
            f"/api/v1/courses/{course_id}/events",
            json={
                "title": "Hibas",
                "starts_at": starts.isoformat(),
                "ends_at": (starts - dt.timedelta(hours=1)).isoformat(),
            },
        )
        assert response.status_code == 422

    async def test_kovetkezo_14_nap(self, client: httpx.AsyncClient, course_id: str) -> None:
        await create_event(client, course_id, "Kozeli", days=3)
        await create_event(client, course_id, "Tavoli", days=40)
        upcoming = (await client.get("/api/v1/events/upcoming")).json()
        titles = [item["title"] for item in upcoming]
        assert titles == ["Kozeli"]
        assert upcoming[0]["course_code"] == "VIAUAC01"
        assert upcoming[0]["days_until"] in (2, 3)
        assert upcoming[0]["is_overdue"] is False

    async def test_lejart_hatarido_megjelenik_es_meg_van_jelolve(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        await create_event(client, course_id, "Lejart", days=-2)
        upcoming = (await client.get("/api/v1/events/upcoming")).json()
        assert upcoming[0]["is_overdue"] is True

    async def test_allapotvaltas(self, client: httpx.AsyncClient, course_id: str) -> None:
        event = await create_event(client, course_id, "Kipipalando")
        response = await client.patch(f"/api/v1/events/{event['id']}", json={"status": "done"})
        assert response.status_code == 200
        assert response.json()["status"] == "done"

    async def test_elmaradt_esemenyek_jelolese(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import housekeeping

        await create_event(client, course_id, "Elmaradt", days=-3)
        await create_event(client, course_id, "Jovobeli", days=5)
        result = await run_job(housekeeping)
        assert result["missed_events"] == 1

        events = (await client.get(f"/api/v1/courses/{course_id}/events")).json()
        by_title = {item["title"]: item["status"] for item in events}
        assert by_title["Elmaradt"] == "missed"
        assert by_title["Jovobeli"] == "scheduled"


class TestIcsFeed:
    async def test_a_feed_ervenyes_naptarat_ad(
        self, client: httpx.AsyncClient, course_id: str, owner: Any
    ) -> None:
        await create_event(client, course_id, "1. ZH", days=7, location="IB028")
        response = await client.get(f"/calendar/{owner.ics_feed_token}.ics")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/calendar")
        body = response.text
        assert body.startswith("BEGIN:VCALENDAR")
        assert body.rstrip().endswith("END:VCALENDAR")
        assert "SUMMARY:Vizsga: VIAUAC01 - 1. ZH" in body
        assert "LOCATION:IB028" in body
        assert "BEGIN:VALARM" in body

    async def test_stabil_uid_a_duplikacio_ellen(
        self, client: httpx.AsyncClient, course_id: str, owner: Any
    ) -> None:
        event = await create_event(client, course_id, "1. ZH")
        first = (await client.get(f"/calendar/{owner.ics_feed_token}.ics")).text
        await client.patch(f"/api/v1/events/{event['id']}", json={"title": "1. ZH (uj)"})
        second = (await client.get(f"/calendar/{owner.ics_feed_token}.ics")).text
        uid = f"UID:{event['id']}@unitrack"
        assert uid in first
        assert uid in second

    async def test_etag_es_304(self, client: httpx.AsyncClient, course_id: str, owner: Any) -> None:
        await create_event(client, course_id, "1. ZH")
        first = await client.get(f"/calendar/{owner.ics_feed_token}.ics")
        etag = first.headers["etag"]
        second = await client.get(
            f"/calendar/{owner.ics_feed_token}.ics", headers={"If-None-Match": etag}
        )
        assert second.status_code == 304
        assert second.content == b""

    async def test_valtozas_utan_az_etag_mas(
        self, client: httpx.AsyncClient, course_id: str, owner: Any
    ) -> None:
        event = await create_event(client, course_id, "1. ZH")
        first = (await client.get(f"/calendar/{owner.ics_feed_token}.ics")).headers["etag"]
        await client.patch(f"/api/v1/events/{event['id']}", json={"status": "done"})
        second = (await client.get(f"/calendar/{owner.ics_feed_token}.ics")).headers["etag"]
        assert first != second

    async def test_lemondott_esemeny_cancelled_statusszal_megy_ki(
        self, client: httpx.AsyncClient, course_id: str, owner: Any
    ) -> None:
        """Nem kimarad, hanem lemondottkent megy - igy a letoltott naptarbol is eltunik."""
        event = await create_event(client, course_id, "Lemondott ZH")
        await client.patch(f"/api/v1/events/{event['id']}", json={"status": "cancelled"})
        body = (await client.get(f"/calendar/{owner.ics_feed_token}.ics")).text
        assert "STATUS:CANCELLED" in body

    async def test_tipus_szerinti_szures(
        self, client: httpx.AsyncClient, course_id: str, owner: Any
    ) -> None:
        await create_event(client, course_id, "Vizsga", kind="exam")
        await create_event(client, course_id, "Konzultacio", kind="consultation")
        body = (
            await client.get(f"/calendar/{owner.ics_feed_token}.ics", params={"kind": "exam"})
        ).text
        assert "Vizsga" in body
        assert "Konzultacio" not in body

    async def test_hibas_token_404_ures_tortelekkel(self, anon_client: httpx.AsyncClient) -> None:
        """Nem szivarogtat letezesi informaciot, es a keresoket kizarja."""
        response = await anon_client.get("/calendar/nemletezotoken.ics")
        assert response.status_code == 404
        assert response.content == b""
        assert response.headers["x-robots-tag"] == "noindex"

    async def test_a_feed_nem_igenyel_bejelentkezest(
        self, client: httpx.AsyncClient, course_id: str, owner: Any, app_instance: Any
    ) -> None:
        """A naptarprogram nem tud fejlecet kuldeni - ezert capability URL."""
        await create_event(client, course_id, "1. ZH")
        transport = httpx.ASGITransport(app=app_instance)
        async with httpx.AsyncClient(transport=transport, base_url="http://teszt") as plain:
            response = await plain.get(f"/calendar/{owner.ics_feed_token}.ics")
            assert response.status_code == 200

    async def test_a_token_cserelheto(
        self, client: httpx.AsyncClient, owner: Any, app_instance: Any
    ) -> None:
        old_token = owner.ics_feed_token
        response = await client.post("/settings/ics/regenerate")
        assert response.status_code == 303

        transport = httpx.ASGITransport(app=app_instance)
        async with httpx.AsyncClient(transport=transport, base_url="http://teszt") as plain:
            assert (await plain.get(f"/calendar/{old_token}.ics")).status_code == 404


class TestKereses:
    async def test_csak_a_feldolgozott_jegyzetekben_keres(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        pending = (
            await client.post(
                f"/api/v1/courses/{course_id}/notes",
                files={"file": ("var.md", make_markdown("kulcsszo alfa"), "text/markdown")},
            )
        ).json()
        ready = (
            await client.post(
                f"/api/v1/courses/{course_id}/notes",
                files={"file": ("kesz.md", make_markdown("kulcsszo beta"), "text/markdown")},
            )
        ).json()
        await run_job(note_process, ready["id"])

        hits = (await client.get("/api/v1/search", params={"q": "kulcsszo"})).json()
        ids = {item["note_id"] for item in hits}
        assert ready["id"] in ids
        assert pending["id"] not in ids

    @pytest.mark.parametrize(
        "query",
        [
            "halozat",  # egyes szam, ekezet nelkul -> tobbes szamu szoveg
            "halozatok",  # pontos egyezes
            "haloz",  # reszben beirt szo (gepeles kozbeni kereses)
            "halozati",  # mas rag
            "tervezes",  # masik szo a szovegben
        ],
    )
    async def test_magyar_tovezes_es_prefix(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any, query: str
    ) -> None:
        """A magyar szotovezes aszimmetrikus, ezert prefix-illesztest hasznalunk."""
        from app.worker.tasks import note_process

        note = (
            await client.post(
                f"/api/v1/courses/{course_id}/notes",
                files={
                    "file": (
                        "halo.md",
                        make_markdown("A halozatok tervezese es a halozati hibakereses"),
                        "text/markdown",
                    )
                },
            )
        ).json()
        await run_job(note_process, note["id"])

        hits = (await client.get("/api/v1/search", params={"q": query})).json()
        assert len(hits) == 1, f"a '{query}' keresofejezes nem talalt"

    @pytest.mark.parametrize(
        ("content", "query"),
        [
            ("A hálózatok tervezése", "halozat"),  # ekezetes szoveg, ekezet nelkuli kereses
            ("A halozatok tervezese", "hálózat"),  # es visszafele
            ("A hálózatok tervezése", "hálózat"),  # mindket oldalon ekezet
        ],
    )
    async def test_ekezetfuggetlen_kereses(
        self,
        client: httpx.AsyncClient,
        course_id: str,
        run_job: Any,
        content: str,
        query: str,
    ) -> None:
        """A hallgato hol ir ekezetet, hol nem - a kereses mindket iranyban talal."""
        from app.worker.tasks import note_process

        note = (
            await client.post(
                f"/api/v1/courses/{course_id}/notes",
                files={"file": ("a.md", make_markdown(content), "text/markdown")},
            )
        ).json()
        await run_job(note_process, note["id"])
        hits = (await client.get("/api/v1/search", params={"q": query})).json()
        assert len(hits) == 1, f"'{query}' nem talalta meg: '{content}'"

    @pytest.mark.parametrize("query", ["...", "!!", "-- ;"])
    async def test_csak_irasjel_nem_dob_hibat(self, client: httpx.AsyncClient, query: str) -> None:
        """Az ures tsquery a Postgresben hibat adna - ezert elore szurunk."""
        response = await client.get("/api/v1/search", params={"q": query})
        assert response.status_code == 200
        assert response.json() == []

    async def test_tul_rovid_kereses_422(self, client: httpx.AsyncClient) -> None:
        assert (await client.get("/api/v1/search", params={"q": "a"})).status_code == 422

    async def test_nincs_talalat(self, client: httpx.AsyncClient) -> None:
        hits = (await client.get("/api/v1/search", params={"q": "egyaltalannincsilyen"})).json()
        assert hits == []
