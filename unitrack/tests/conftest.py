"""Kozos teszt-elokeszites.

Tervezesi dontesek:

* **Valodi PostgreSQL.** A sema reszleges indexeket, natv enumokat, CHECK
  megkoteseket es `tsvector` triggert hasznal - ezeket SQLite nem tudja
  utanozni, igy egy SQLite-os teszt csak latszolag ellenorizne a kodot.
* **Valodi S3 API.** A tesztekben `moto` szerver fut: ugyanaz a boto3 kodut
  es ugyanazok a hibakodok, Docker nelkul. Igy a tesztek a CI-ban es a
  fejlesztoi gepen egyformán futnak.
* **A worker feladatait kozvetlenul hivjuk**, nem arq-folyamatban. Ez
  determinisztikus: nincs varakozas, nincs idozitesi bizonytalansag, es a
  hibainjektalt agak is pontosan ellenorizhetok.
* Minden teszt tiszta adatbazist kap (`TRUNCATE`), de a semat csak egyszer
  epitjuk fel - ez masodpercek helyett millisecundumokat jelent tesztenkent.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = "postgresql+asyncpg://unitrack:unitrack@127.0.0.1:5432/unitrack_test"
DEFAULT_REDIS = "redis://127.0.0.1:6379/15"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


@pytest.fixture(scope="session")
def s3_server() -> Iterator[str]:
    """S3-kompatibilis szerver a tesztek idejere (moto)."""
    port = _free_port()
    process = subprocess.Popen(
        [sys.executable, "-m", "moto.server", "-p", str(port), "-H", "127.0.0.1"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    endpoint = f"http://127.0.0.1:{port}"
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                break
        except OSError:
            time.sleep(0.2)
    else:
        process.terminate()
        pytest.fail("a moto S3 szerver nem indult el")
    try:
        yield endpoint
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.fixture(scope="session", autouse=True)
def test_environment(s3_server: str) -> Iterator[None]:
    """A teszt-kornyezet valtozoi. A valodi `.env` nem szolhat bele."""
    values = {
        "UNITRACK_ENV": "test",
        "UNITRACK_LOG_LEVEL": "WARNING",
        "UNITRACK_LOG_FORMAT": "console",
        "UNITRACK_RELEASE": "test",
        "UNITRACK_SECRET_KEY": "teszt-titok-csak-a-tesztekhez-0123456789",
        "UNITRACK_DATABASE_URL": os.environ.get("UNITRACK_TEST_DATABASE_URL", DEFAULT_DB),
        "UNITRACK_REDIS_URL": os.environ.get("UNITRACK_TEST_REDIS_URL", DEFAULT_REDIS),
        "UNITRACK_S3_ENDPOINT_URL": s3_server,
        "UNITRACK_S3_ACCESS_KEY": "teszt",
        "UNITRACK_S3_SECRET_KEY": "teszt-titok",
        "UNITRACK_S3_BUCKET": "unitrack-test",
        "UNITRACK_OWNER_EMAIL": "teszt@example.test",
        "UNITRACK_GITHUB_TOKEN": "",
        "UNITRACK_FAULT_INJECT": "",
    }
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    # A kornyezeti valtozok elsobbseget elveznek a `.env` fajllal szemben
    # (pydantic-settings sorrend), ezert a fejlesztoi gepen levo `.env` nem
    # tudja felulirni a teszt-beallitasokat.

    from app.config import get_settings

    get_settings.cache_clear()
    yield
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    get_settings.cache_clear()


@pytest.fixture(scope="session")
def settings(test_environment: None) -> Any:
    from app.config import get_settings

    return get_settings()


@pytest.fixture(scope="session")
def prepared_schema(settings: Any) -> Iterator[None]:
    """A sema egyszeri felallitasa - Alembic migraciokkal, nem `create_all`-lal.

    Azert a migraciokkal, mert igy a tesztek ugyanazt a semat latjak, amit a
    telepites letrehoz - beleertve a `tsvector` triggert, ami csak a 0002-es
    migracioban szerepel. Ez egyben a migraciok fustteszte is.

    Alfolyamatban fut, mert az Alembic `env.py` sajat esemenyciklust indit
    (`asyncio.run`), ami egy mar futo ciklusban hibat adna.
    """
    for direction in ("downgrade", "upgrade"):
        target = "base" if direction == "downgrade" else "head"
        result = subprocess.run(
            [sys.executable, "-m", "alembic", direction, target],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            pytest.fail(f"az alembic {direction} {target} elbukott:\n{result.stderr[-2000:]}")
    yield


@pytest.fixture
async def db_session(prepared_schema: None, settings: Any) -> AsyncIterator[Any]:
    """Tiszta adatbazis minden teszthez.

    Az engine a teszt **elejen** is eldobodik: minden teszt sajat
    esemenyciklust kap, es egy korabbi ciklushoz kotott kapcsolat
    hasznalhatatlan lenne ("attached to a different loop").
    """
    from sqlalchemy import text

    from app.db import dispose_engine, get_engine, get_session_factory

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
    factory = get_session_factory(settings)
    async with factory() as session:
        yield session
    await dispose_engine()


@pytest.fixture
async def storage(settings: Any) -> AsyncIterator[Any]:
    """Tiszta objektumtar minden teszthez."""
    from app.storage import ObjectStorage, reset_storage

    reset_storage()
    store = ObjectStorage(settings)
    await store.ensure_bucket()
    await store.delete_prefix("notes/")
    await store.delete_prefix("materials/")
    await store.delete_prefix("quarantine/")
    yield store
    reset_storage()
