"""Az API-szerzodes integracios tesztjei valodi adatbazis ellen.

Amit itt ellenorzunk, es egysegteszttel nem lehetne: a megkotesek tenyleges
ervenyesulese, a hibaformatum (RFC 9457), a hozzaferes-ellenorzes es a
hitelesites ket utja.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.integration


class TestHitelesites:
    async def test_belepes_nelkul_az_api_401_problem_json(
        self, anon_client: httpx.AsyncClient
    ) -> None:
        response = await anon_client.get("/api/v1/semesters")
        assert response.status_code == 401
        assert response.headers["content-type"].startswith("application/problem+json")
        body = response.json()
        assert body["status"] == 401
        assert body["type"].endswith("/unauthenticated")
        assert body["instance"] == "/api/v1/semesters"

    async def test_belepes_nelkul_a_html_a_loginra_iranyit(
        self, anon_client: httpx.AsyncClient
    ) -> None:
        response = await anon_client.get("/")
        assert response.status_code == 303
        assert response.headers["location"] == "/login"

    async def test_hibas_jelszo_ugyanazt_a_hibat_adja(self, anon_client: httpx.AsyncClient) -> None:
        await anon_client.get("/login")
        csrf = anon_client.cookies.get("unitrack_csrf")
        for email in ("teszt@example.test", "nemletezik@example.test"):
            response = await anon_client.post(
                "/login", data={"email": email, "password": "rossz", "_csrf": csrf}
            )
            assert response.status_code == 401
            assert "Hibas e-mail cim vagy jelszo" in response.text

    async def test_csrf_nelkul_nem_lehet_irni(self, client: httpx.AsyncClient) -> None:
        response = await client.post(
            "/semesters",
            data={"code": "2030/31/1", "start_date": "2030-09-01", "end_date": "2031-01-31"},
            headers={"X-CSRF-Token": ""},
        )
        assert response.status_code == 403

    async def test_bearer_token_mukodik_cookie_nelkul(
        self, client: httpx.AsyncClient, app_instance: Any
    ) -> None:
        created = await client.post("/api/v1/tokens", json={"name": "CI", "scope": "read"})
        assert created.status_code == 201
        raw = created.json()["token"]
        assert raw.startswith("ut_")

        transport = httpx.ASGITransport(app=app_instance)
        async with httpx.AsyncClient(transport=transport, base_url="http://teszt") as api:
            me = await api.get("/api/v1/me", headers={"Authorization": f"Bearer {raw}"})
            assert me.status_code == 200
            assert me.json()["scope"] == "read"

            # A `read` kor nem irhat - a CSRF itt nem ervenyes vedelem,
            # mert a token nem cookie-alapu.
            write = await api.post(
                "/api/v1/semesters",
                json={"code": "2031/32/1", "start_date": "2031-09-01", "end_date": "2032-01-31"},
                headers={"Authorization": f"Bearer {raw}"},
            )
            assert write.status_code == 403

            bad = await api.get("/api/v1/me", headers={"Authorization": "Bearer ut_nemletezik"})
            assert bad.status_code == 401

    async def test_visszavont_token_nem_mukodik(
        self, client: httpx.AsyncClient, app_instance: Any
    ) -> None:
        created = (
            await client.post("/api/v1/tokens", json={"name": "visszavont", "scope": "write"})
        ).json()
        revoke = await client.delete(f"/api/v1/tokens/{created['id']}")
        assert revoke.status_code == 204

        transport = httpx.ASGITransport(app=app_instance)
        async with httpx.AsyncClient(transport=transport, base_url="http://teszt") as api:
            response = await api.get(
                "/api/v1/me", headers={"Authorization": f"Bearer {created['token']}"}
            )
            assert response.status_code == 401


class TestSzemeszterApi:
    async def test_letrehozas_es_listazas(self, client: httpx.AsyncClient) -> None:
        response = await client.post(
            "/api/v1/semesters",
            json={
                "code": "2026/27/1",
                "start_date": "2026-09-01",
                "end_date": "2027-01-31",
                "label": "Osz",
            },
        )
        assert response.status_code == 201
        created = response.json()
        assert created["code"] == "2026/27/1"
        assert created["is_archived"] is False

        listing = await client.get("/api/v1/semesters")
        assert listing.status_code == 200
        assert [item["code"] for item in listing.json()] == ["2026/27/1"]

    async def test_duplikalt_kod_409(self, client: httpx.AsyncClient, semester_id: str) -> None:
        response = await client.post(
            "/api/v1/semesters",
            json={"code": "2026/27/1", "start_date": "2026-09-01", "end_date": "2027-01-31"},
        )
        assert response.status_code == 409
        assert response.json()["errors"]["code"]

    @pytest.mark.parametrize(
        ("payload", "field"),
        [
            ({"code": "hibas", "start_date": "2026-09-01", "end_date": "2027-01-31"}, "code"),
            ({"code": "2026/27/1", "start_date": "2027-09-01", "end_date": "2026-01-31"}, None),
        ],
    )
    async def test_ervenytelen_adat_422(
        self, client: httpx.AsyncClient, payload: dict[str, str], field: str | None
    ) -> None:
        response = await client.post("/api/v1/semesters", json=payload)
        assert response.status_code == 422
        assert response.headers["content-type"].startswith("application/problem+json")

    async def test_archivalas(self, client: httpx.AsyncClient, semester_id: str) -> None:
        response = await client.patch(
            f"/api/v1/semesters/{semester_id}", json={"is_archived": True}
        )
        assert response.status_code == 200
        assert response.json()["is_archived"] is True

    async def test_nem_letezo_azonosito_404(self, client: httpx.AsyncClient) -> None:
        response = await client.get("/api/v1/semesters/01999999-9999-7999-8999-999999999999")
        assert response.status_code == 404

    async def test_torles_kaszkadol(
        self, client: httpx.AsyncClient, semester_id: str, course_id: str
    ) -> None:
        response = await client.delete(f"/api/v1/semesters/{semester_id}")
        assert response.status_code == 204
        assert (await client.get(f"/api/v1/courses/{course_id}")).status_code == 404


class TestTargyApi:
    async def test_letrehozas_es_osszesitok(
        self, client: httpx.AsyncClient, semester_id: str
    ) -> None:
        for index, (code, credits) in enumerate([("A1", 5), ("A2", 3)]):
            response = await client.post(
                f"/api/v1/semesters/{semester_id}/courses",
                json={
                    "code": code,
                    "title": f"Targy {index}",
                    "credits": credits,
                    "kind": "lecture",
                },
            )
            assert response.status_code == 201

        semesters = (await client.get("/api/v1/semesters")).json()
        assert semesters[0]["course_count"] == 2
        assert semesters[0]["credit_total"] == 8

    async def test_a_targykod_kis_nagybetu_fuggetlenul_egyedi(
        self, client: httpx.AsyncClient, semester_id: str, course_id: str
    ) -> None:
        response = await client.post(
            f"/api/v1/semesters/{semester_id}/courses",
            json={"code": "viauac01", "title": "Masik", "credits": 2, "kind": "practice"},
        )
        assert response.status_code == 409

    async def test_ugyanaz_a_kod_ket_szemeszterben_megengedett(
        self, client: httpx.AsyncClient, semester_id: str, course_id: str
    ) -> None:
        other = (
            await client.post(
                "/api/v1/semesters",
                json={"code": "2026/27/2", "start_date": "2027-02-01", "end_date": "2027-06-30"},
            )
        ).json()
        response = await client.post(
            f"/api/v1/semesters/{other['id']}/courses",
            json={
                "code": "VIAUAC01",
                "title": "Ugyanaz masik felevben",
                "credits": 5,
                "kind": "lecture",
            },
        )
        assert response.status_code == 201

    async def test_teljesitett_allapothoz_jegy_kell(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        response = await client.patch(f"/api/v1/courses/{course_id}", json={"status": "completed"})
        assert response.status_code == 422
        assert "grade" in response.json()["errors"]

        ok = await client.patch(
            f"/api/v1/courses/{course_id}", json={"status": "completed", "grade": 5}
        )
        assert ok.status_code == 200
        assert ok.json()["grade"] == 5

    @pytest.mark.parametrize("credits", [-1, 31])
    async def test_kredit_tartomany(
        self, client: httpx.AsyncClient, semester_id: str, credits: int
    ) -> None:
        response = await client.post(
            f"/api/v1/semesters/{semester_id}/courses",
            json={"code": f"X{credits}", "title": "T", "credits": credits, "kind": "lecture"},
        )
        assert response.status_code == 422

    async def test_szures(self, client: httpx.AsyncClient, semester_id: str) -> None:
        await client.post(
            f"/api/v1/semesters/{semester_id}/courses",
            json={"code": "GY1", "title": "Gyakorlat", "credits": 2, "kind": "practice"},
        )
        await client.post(
            f"/api/v1/semesters/{semester_id}/courses",
            json={"code": "EA1", "title": "Eloadas", "credits": 4, "kind": "lecture"},
        )
        practices = (
            await client.get(
                f"/api/v1/semesters/{semester_id}/courses", params={"kind": "practice"}
            )
        ).json()
        assert [item["code"] for item in practices] == ["GY1"]


class TestRendszervegpontok:
    async def test_healthz_nem_ellenorzi_a_fuggosegeket(
        self, anon_client: httpx.AsyncClient
    ) -> None:
        response = await anon_client.get("/healthz")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

    async def test_readyz_ellenorzi_a_fuggosegeket(self, anon_client: httpx.AsyncClient) -> None:
        response = await anon_client.get("/readyz")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ready"
        assert body["checks"]["database"] is True
        assert body["checks"]["object_storage"] is True

    async def test_metrics_prometheus_formatum(self, anon_client: httpx.AsyncClient) -> None:
        response = await anon_client.get("/metrics")
        assert response.status_code == 200
        assert "text/plain" in response.headers["content-type"]
        assert "unitrack_http_requests_total" in response.text
        assert "unitrack_build_info" in response.text

    async def test_slo_vegpont_a_kodbol_adja_a_celokat(
        self, anon_client: httpx.AsyncClient
    ) -> None:
        response = await anon_client.get("/slo")
        names = {item["name"] for item in response.json()["slos"]}
        assert names == {"availability", "latency", "processing_freshness"}

    async def test_openapi_sema_generalhato(self, anon_client: httpx.AsyncClient) -> None:
        response = await anon_client.get("/api/v1/openapi.json")
        assert response.status_code == 200
        spec = response.json()
        assert spec["info"]["title"] == "UniTrack"
        assert "/api/v1/courses/{course_id}/notes" in spec["paths"]

    async def test_kereskoveto_azonosito_a_valaszban(self, anon_client: httpx.AsyncClient) -> None:
        response = await anon_client.get("/healthz")
        assert len(response.headers["x-request-id"]) == 16

    async def test_sajat_kereskoveto_azonosito_atvetele(
        self, anon_client: httpx.AsyncClient
    ) -> None:
        response = await anon_client.get("/healthz", headers={"X-Request-Id": "sajat-azonosito"})
        assert response.headers["x-request-id"] == "sajat-azonosito"
