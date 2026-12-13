"""A jegyzet-eletciklus es a feldolgozasi allapotgep integracios tesztjei.

Ez a fajl a **2. es 3. dokumentalt felhasznaloi folyamat** gepi bizonyiteka
(`docs/user-flows.md`): feltoltes -> aszinkron feldolgozas -> preview, illetve
hiba -> ujraprobalkozas -> degradalt allapot -> utanpotlas.

A worker feladatait kozvetlenul hivjuk (`run_job`), igy minden hibaag
determinisztikusan eloallithato, idozitesi bizonytalansag nelkul.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from tests.integration.conftest import make_markdown, make_pdf, make_png

pytestmark = pytest.mark.integration


async def upload(
    client: httpx.AsyncClient, course_id: str, name: str, data: bytes, mime: str
) -> dict[str, Any]:
    response = await client.post(
        f"/api/v1/courses/{course_id}/notes", files={"file": (name, data, mime)}
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


class TestFeltoltesiKapu:
    async def test_a_feltoltes_pending_allapotban_ter_vissza(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        """A keres csak rogziti a szandekot - a feldolgozas aszinkron."""
        note = await upload(client, course_id, "eloadas.pdf", make_pdf(3), "application/pdf")
        assert note["processing_status"] == "pending"
        assert note["processing_attempts"] == 0
        assert note["page_count"] is None
        assert note["has_preview"] is False
        assert note["title"] == "eloadas"

    async def test_duplikatum_409_es_a_meglevore_mutat(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        data = make_pdf(2, marker="azonos")
        first = await upload(client, course_id, "a.pdf", data, "application/pdf")
        response = await client.post(
            f"/api/v1/courses/{course_id}/notes",
            files={"file": ("masik-nev.pdf", data, "application/pdf")},
        )
        assert response.status_code == 409
        assert response.json()["existing_note_id"] == first["id"]

    @pytest.mark.parametrize(
        ("name", "data", "mime"),
        [
            ("v.exe", b"MZ\x90\x00" * 20, "application/x-dosexec"),
            ("a.zip", b"PK\x03\x04" * 20, "application/zip"),
            ("video.mp4", b"\x00\x00\x00\x18ftypmp42", "video/mp4"),
        ],
    )
    async def test_nem_engedelyezett_tipus_415(
        self, client: httpx.AsyncClient, course_id: str, name: str, data: bytes, mime: str
    ) -> None:
        response = await client.post(
            f"/api/v1/courses/{course_id}/notes", files={"file": (name, data, mime)}
        )
        assert response.status_code == 415

    async def test_ures_fajl_elutasitva(self, client: httpx.AsyncClient, course_id: str) -> None:
        response = await client.post(
            f"/api/v1/courses/{course_id}/notes",
            files={"file": ("ures.pdf", b"", "application/pdf")},
        )
        assert response.status_code == 415

    async def test_mas_targyahoz_nem_lehet_feltolteni(self, client: httpx.AsyncClient) -> None:
        response = await client.post(
            "/api/v1/courses/01999999-9999-7999-8999-999999999999/notes",
            files={"file": ("a.pdf", make_pdf(), "application/pdf")},
        )
        assert response.status_code == 404


class TestBoldogUt:
    async def test_pdf_feldolgozas_vegig(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "halozatok.pdf", make_pdf(5), "application/pdf")
        outcome = await run_job(note_process, note["id"])
        assert outcome == "ready"

        final = (await client.get(f"/api/v1/notes/{note['id']}")).json()
        assert final["processing_status"] == "ready"
        assert final["page_count"] == 5
        assert final["detected_mime"] == "application/pdf"
        assert final["has_preview"] is True
        assert final["processed_at"] is not None
        assert final["processing_error"] is None

    async def test_markdown_szovege_kereshetove_valik(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        note = await upload(
            client,
            course_id,
            "jegyzet.md",
            make_markdown("A DNS a nevfeloldast vegzi, a TLS a titkositast."),
            "text/markdown",
        )
        assert await run_job(note_process, note["id"]) == "ready"

        hits = (await client.get("/api/v1/search", params={"q": "nevfeloldas"})).json()
        assert len(hits) == 1
        assert hits[0]["note_id"] == note["id"]
        assert "<mark>" in hits[0]["headline"]

    async def test_png_belyegkep_keszul(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "abra.png", make_png(), "image/png")
        assert await run_job(note_process, note["id"]) == "ready"
        final = (await client.get(f"/api/v1/notes/{note['id']}")).json()
        assert final["has_preview"] is True
        assert final["page_count"] is None

    async def test_letoltes_atiranyitas_idokorlatos_hivatkozasra(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "a.pdf", make_pdf(), "application/pdf")
        await run_job(note_process, note["id"])
        response = await client.get(f"/api/v1/notes/{note['id']}/file")
        assert response.status_code == 302
        location = response.headers["location"]
        assert "X-Amz-Signature" in location
        assert "X-Amz-Expires=300" in location

    async def test_elonezet_atiranyitas(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "a.pdf", make_pdf(), "application/pdf")
        await run_job(note_process, note["id"])
        assert (await client.get(f"/api/v1/notes/{note['id']}/preview")).status_code == 302

    async def test_a_feldolgozas_idempotens(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        """Ketszeri feldolgozas ugyanazt az allapotot adja - a backfill feltetele."""
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "a.pdf", make_pdf(3), "application/pdf")
        await run_job(note_process, note["id"])
        first = (await client.get(f"/api/v1/notes/{note['id']}")).json()

        await client.post(f"/api/v1/notes/{note['id']}/reprocess")
        await run_job(note_process, note["id"])
        second = (await client.get(f"/api/v1/notes/{note['id']}")).json()

        assert second["processing_status"] == first["processing_status"] == "ready"
        assert second["page_count"] == first["page_count"]
        assert second["text_excerpt"] == first["text_excerpt"]


class TestHibaEsHelyreallitas:
    """A 3. dokumentalt folyamat: hiba -> retry -> degradalt -> helyreallitas."""

    async def test_atmeneti_hiba_ujraprobalkozasra_kerul(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "a.pdf", make_pdf(), "application/pdf")
        outcome = await run_job(note_process, note["id"], faults="storage_down")
        assert outcome == "retry"

        state = (await client.get(f"/api/v1/notes/{note['id']}")).json()
        assert state["processing_status"] == "pending"
        assert state["processing_attempts"] == 1
        assert "ujraprob" in state["processing_error"].lower()

    async def test_a_hiba_elmultaval_ongyogyul(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "a.pdf", make_pdf(2), "application/pdf")
        await run_job(note_process, note["id"], faults="storage_down")
        assert await run_job(note_process, note["id"]) == "ready"

        state = (await client.get(f"/api/v1/notes/{note['id']}")).json()
        assert state["processing_status"] == "ready"
        assert state["processing_attempts"] == 2
        assert state["processing_error"] is None

    async def test_a_probalkozasi_budzse_kimerul(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.services.notes import MAX_PROCESSING_ATTEMPTS
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "a.pdf", make_pdf(), "application/pdf")
        outcomes = [
            await run_job(note_process, note["id"], faults="storage_down")
            for _ in range(MAX_PROCESSING_ATTEMPTS)
        ]
        assert outcomes[-1] == "failed"
        assert outcomes[:-1] == ["retry"] * (MAX_PROCESSING_ATTEMPTS - 1)

        state = (await client.get(f"/api/v1/notes/{note['id']}")).json()
        assert state["processing_status"] == "failed"
        assert state["processing_attempts"] == MAX_PROCESSING_ATTEMPTS

    async def test_kezi_ujraprobalkozas_friss_budzsevel_indul(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "a.pdf", make_pdf(), "application/pdf")
        for _ in range(5):
            await run_job(note_process, note["id"], faults="storage_down")

        response = await client.post(f"/api/v1/notes/{note['id']}/reprocess")
        assert response.status_code == 200
        assert response.json()["processing_attempts"] == 0

        assert await run_job(note_process, note["id"]) == "ready"

    async def test_nem_kritikus_lepes_hibaja_reszleges_allapot(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "a.pdf", make_pdf(4), "application/pdf")
        assert await run_job(note_process, note["id"], faults="note_preview_fail") == "partial"

        state = (await client.get(f"/api/v1/notes/{note['id']}")).json()
        assert state["processing_status"] == "partial"
        # A kotelezo lepesek sikerultek - a jegyzet hasznalhato.
        assert state["page_count"] == 4
        assert state["has_preview"] is False
        assert state["processing_error"]
        assert state["processed_at"] is not None

    async def test_tipuselteres_karantenba_kerul(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "alcazott.pdf", make_png(), "application/pdf")
        assert await run_job(note_process, note["id"]) == "quarantined"

        state = (await client.get(f"/api/v1/notes/{note['id']}")).json()
        assert state["processing_status"] == "quarantined"
        assert state["declared_mime"] == "application/pdf"
        assert state["detected_mime"] == "image/png"

    async def test_karantenbol_nincs_letoltes_es_nincs_ujraprobalkozas(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "alcazott.pdf", make_png(), "application/pdf")
        await run_job(note_process, note["id"])

        assert (await client.get(f"/api/v1/notes/{note['id']}/file")).status_code == 410
        assert (await client.get(f"/api/v1/notes/{note['id']}/preview")).status_code == 404
        assert (await client.post(f"/api/v1/notes/{note['id']}/reprocess")).status_code == 410

    async def test_backfill_befejezi_a_reszleges_rekordot(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_backfill, note_process

        note = await upload(client, course_id, "a.pdf", make_pdf(3), "application/pdf")
        await run_job(note_process, note["id"], faults="note_preview_fail")

        assert await run_job(note_backfill) == 1
        assert await run_job(note_process, note["id"]) == "ready"
        state = (await client.get(f"/api/v1/notes/{note['id']}")).json()
        assert state["has_preview"] is True

    async def test_backfill_a_karantent_nem_bantja(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_backfill, note_process

        note = await upload(client, course_id, "hamis.pdf", make_png(), "application/pdf")
        await run_job(note_process, note["id"])
        assert await run_job(note_backfill) == 0
        state = (await client.get(f"/api/v1/notes/{note['id']}")).json()
        assert state["processing_status"] == "quarantined"

    async def test_lease_lejarat_visszateszi_a_beakadt_munkat(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any, settings: Any
    ) -> None:
        """Osszeomlas-biztonsag: a kilott worker munkaja nem veszik el."""
        import datetime as dt

        from app.db import get_session_factory
        from app.models import NoteStatus
        from app.services import notes as notes_service
        from app.worker.tasks import lease_reaper, note_process

        note = await upload(client, course_id, "a.pdf", make_pdf(), "application/pdf")

        factory = get_session_factory(settings)
        async with factory() as session:
            claimed = await notes_service.claim_for_processing(session, note["id"])
            assert claimed is not None
            # A worker "osszeomlik": a lease lejart, de az allapot `processing`.
            claimed.lease_expires_at = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5)
            await session.commit()

        state = (await client.get(f"/api/v1/notes/{note['id']}")).json()
        assert state["processing_status"] == NoteStatus.PROCESSING.value

        await run_job(lease_reaper)
        state = (await client.get(f"/api/v1/notes/{note['id']}")).json()
        assert state["processing_status"] == NoteStatus.PENDING.value

        assert await run_job(note_process, note["id"]) == "ready"

    async def test_ervenyes_lease_alatt_mas_worker_nem_veszi_el(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any, settings: Any
    ) -> None:
        from app.db import get_session_factory
        from app.services import notes as notes_service
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "a.pdf", make_pdf(), "application/pdf")
        factory = get_session_factory(settings)
        async with factory() as session:
            assert await notes_service.claim_for_processing(session, note["id"]) is not None
            await session.commit()

        # A masodik worker nem dolgozhat ugyanazon.
        assert await run_job(note_process, note["id"]) == "skipped"

    async def test_a_job_run_naplo_rogziti_a_hibaagat(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any
    ) -> None:
        from app.worker.tasks import note_process

        note = await upload(client, course_id, "a.pdf", make_pdf(), "application/pdf")
        await run_job(note_process, note["id"], faults="storage_down")
        await run_job(note_process, note["id"])

        runs = (await client.get("/api/v1/jobs", params={"limit": 20})).json()
        mine = [item for item in runs if item["entity_id"] == note["id"]]
        assert len(mine) == 2
        statuses = {item["status"] for item in mine}
        assert statuses == {"failed", "succeeded"}
        failed = next(item for item in mine if item["status"] == "failed")
        assert failed["error_class"] == "TransientFailure"
        assert failed["attempt"] == 1
        assert failed["duration_ms"] is not None


class TestTorles:
    async def test_torles_utan_a_jegyzet_eltunik(
        self, client: httpx.AsyncClient, course_id: str
    ) -> None:
        note = await upload(client, course_id, "a.pdf", make_pdf(), "application/pdf")
        assert (await client.delete(f"/api/v1/notes/{note['id']}")).status_code == 204
        assert (await client.get(f"/api/v1/notes/{note['id']}")).status_code == 404

    async def test_torles_a_szemetgyujtore_bizza_az_objektumot(
        self, client: httpx.AsyncClient, course_id: str, run_job: Any, settings: Any
    ) -> None:
        """A HTTP keres nem blokkol az objektumtaron (01-es dok. 7. szakasz)."""
        from sqlalchemy import select

        from app.db import get_session_factory
        from app.models import PendingDeletion
        from app.worker.tasks import note_process, storage_gc

        note = await upload(client, course_id, "a.pdf", make_pdf(), "application/pdf")
        await run_job(note_process, note["id"])
        await client.delete(f"/api/v1/notes/{note['id']}")

        factory = get_session_factory(settings)
        async with factory() as session:
            rows = list((await session.execute(select(PendingDeletion))).scalars())
        # Az eredeti fajl es az elonezet is torlesre var.
        assert len(rows) == 2
        assert all(row.deleted_at is None for row in rows)

        assert await run_job(storage_gc) == 2

        async with factory() as session:
            rows = list((await session.execute(select(PendingDeletion))).scalars())
        assert all(row.deleted_at is not None for row in rows)
