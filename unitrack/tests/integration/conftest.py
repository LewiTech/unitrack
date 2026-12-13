"""Integracios tesztek elokeszitese.

Az alkalmazast ASGI-transzporttal hivjuk (nincs halozati szerver), de a
Postgres, az S3 API es - ha elerheto - a Redis valodi. A worker feladatait
kozvetlenul hivjuk, igy nincs idozitesi bizonytalansag.
"""

from __future__ import annotations

import datetime as dt
import io
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest
from PIL import Image
from pypdf import PdfWriter
from sqlalchemy import text

OWNER_EMAIL = "teszt@example.test"
OWNER_PASSWORD = "teszt-jelszo-1234"


def make_pdf(pages: int = 2, marker: str | None = None) -> bytes:
    """Egyedi tartalmu PDF: a checksum-alapu duplikatumszures igy nem lep be."""
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=280)
    writer.add_metadata({"/Title": marker or f"teszt-{dt.datetime.now().timestamp()}"})
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def make_png(color: str = "#336699") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (640, 480), color).save(buffer, format="PNG")
    return buffer.getvalue()


def make_markdown(text_body: str = "DNS nevfeloldas es TLS terminalas") -> bytes:
    return f"# Halozatok\n\n{text_body}\n".encode()


@pytest.fixture
async def clean_db(prepared_schema: None, settings: Any) -> AsyncIterator[None]:
    """Tiszta tablak minden teszt elott; a sema marad."""
    from app.db import dispose_engine, get_engine

    # Minden teszt sajat esemenyciklusban fut, ezert a korabbi ciklushoz
    # kotott kapcsolatokat el kell engedni, mielott ujakat nyitunk.
    await dispose_engine()
    engine = get_engine(settings)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE app_user, api_token, semester, course, note, material,"
                " course_event, repo_link, job_run, pending_deletion"
                " RESTART IDENTITY CASCADE"
            )
        )
    yield
    await dispose_engine()


@pytest.fixture
async def owner(clean_db: None, settings: Any) -> Any:
    """A rendszer egyetlen felhasznaloja, a CLI-vel azonos modon letrehozva."""
    from app.db import get_session_factory
    from app.models import User
    from app.security import generate_token, hash_password

    factory = get_session_factory(settings)
    async with factory() as session:
        user = User(
            email=OWNER_EMAIL,
            password_hash=hash_password(OWNER_PASSWORD),
            display_name="Teszt Hallgato",
            ics_feed_token=generate_token(24),
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user


@pytest.fixture
async def app_instance(owner: Any, storage: Any) -> Any:
    """Uj alkalmazas-peldany tesztenkent.

    Az alkalmazas `lifespan`-jat szandekosan nem futtatjuk: a bucketot es a
    semat a fixture-ok mar elokeszitettek, es igy nem indul el ketszer a
    naplozas- es metrikakonfiguracio.
    """
    from app.main import create_app
    from app.storage import reset_storage

    reset_storage()
    return create_app()


@pytest.fixture
async def anon_client(app_instance: Any) -> AsyncIterator[httpx.AsyncClient]:
    """Bejelentkezes nelkuli kliens."""
    transport = httpx.ASGITransport(app=app_instance)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://teszt", follow_redirects=False, timeout=30
    ) as client:
        yield client


@pytest.fixture
async def client(anon_client: httpx.AsyncClient) -> httpx.AsyncClient:
    """Bejelentkezett kliens, ervenyes CSRF jelzovel."""
    await anon_client.get("/login")
    csrf = anon_client.cookies.get("unitrack_csrf")
    assert csrf, "a login oldal nem allitott be CSRF cookie-t"
    response = await anon_client.post(
        "/login", data={"email": OWNER_EMAIL, "password": OWNER_PASSWORD, "_csrf": csrf}
    )
    assert response.status_code == 303, response.text[:300]
    anon_client.headers["X-CSRF-Token"] = csrf
    return anon_client


@pytest.fixture
def hx() -> dict[str, str]:
    """HTMX kerest jelzo fejlec."""
    return {"HX-Request": "true"}


@pytest.fixture
async def semester_id(client: httpx.AsyncClient) -> str:
    response = await client.post(
        "/api/v1/semesters",
        json={"code": "2026/27/1", "start_date": "2026-09-01", "end_date": "2027-01-31"},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


@pytest.fixture
async def course_id(client: httpx.AsyncClient, semester_id: str) -> str:
    response = await client.post(
        f"/api/v1/semesters/{semester_id}/courses",
        json={
            "code": "VIAUAC01",
            "title": "Felho es DevOps",
            "credits": 5,
            "kind": "lecture",
        },
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


@pytest.fixture
def run_job(settings: Any) -> Callable[..., Any]:
    """A worker feladatainak kozvetlen hivasa, megadott hibainjektalassal.

    Igy a tesztek determinisztikusak: nincs varakozas a sorra, es a hibaagak
    pontosan abban a sorrendben jatszodnak le, ahogy a teszt leirja.
    """
    from app.config import Settings

    async def _run(func: Any, *args: Any, faults: str = "") -> Any:
        job_settings = Settings(
            fault_inject=faults,
            database_url=settings.database_url,
            redis_url=settings.redis_url,
            s3_endpoint_url=settings.s3_endpoint_url,
            s3_access_key=settings.s3_access_key.get_secret_value(),
            s3_secret_key=settings.s3_secret_key.get_secret_value(),
            s3_bucket=settings.s3_bucket,
            secret_key=settings.secret_key.get_secret_value(),
        )
        return await func({"settings": job_settings, "job_id": "teszt"}, *args)

    return _run
