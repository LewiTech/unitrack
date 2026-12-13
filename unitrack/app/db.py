"""Adatbazis-kapcsolat es sessionkezeles.

Az SQLAlchemy 2.0 async API-t hasznaljuk asyncpg driverrel. A megkotesek
nevkonvencioja explicit: igy az Alembic autogenerate stabil, deterministikus
nevekkel dolgozik, es a migraciok visszafele is biztonsagosan lepethetok.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import MetaData, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import Settings, get_settings

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Minden ORM modell kozos oseme."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def create_engine(settings: Settings | None = None) -> AsyncEngine:
    """Uj engine letrehozasa. A statement timeout vedi a poolt a beakadt keresektol."""
    cfg = settings or get_settings()
    return create_async_engine(
        cfg.database_url,
        pool_size=cfg.db_pool_size,
        max_overflow=cfg.db_max_overflow,
        pool_pre_ping=True,
        echo=False,
        connect_args={
            "server_settings": {
                "application_name": f"{cfg.service_name}-{cfg.env}",
                "statement_timeout": str(cfg.db_statement_timeout_ms),
            }
        },
    )


def get_engine(settings: Settings | None = None) -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_engine(settings)
    return _engine


def get_session_factory(settings: Settings | None = None) -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(settings),
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI fuggoseg: keresenkent egy tranzakcio."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def check_database(engine: AsyncEngine | None = None) -> bool:
    """Keszenlegi ellenorzes: valoban kiszolgal-e az adatbazis."""
    target = engine or get_engine()
    async with target.connect() as conn:
        result = await conn.execute(text("SELECT 1"))
        return bool(result.scalar_one() == 1)


async def dispose_engine() -> None:
    """Leallitaskor a kapcsolatok rendezett bontasa."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None


@asynccontextmanager
async def savepoint(session: AsyncSession) -> AsyncIterator[None]:
    """SAVEPOINT egy olyan muvelet korul, ami utkozhet.

    Miert nem `session.rollback()`? Az a **teljes** tranzakciot visszaallitja es
    minden betoltott objektumot ervenytelenit - igy a hibakezelo utvonalon a mar
    beolvasott felhasznalo ujratoltese lusta I/O-t valtana ki az esemenyciklus
    rossz pontjan (`MissingGreenlet`). A SAVEPOINT csak a hibas muveletet
    vonja vissza, a session tovabb hasznalhato marad.
    """
    nested = await session.begin_nested()
    try:
        yield
    except Exception:
        if nested.is_active:
            await nested.rollback()
        raise
    else:
        await nested.commit()


def forget(session: AsyncSession, instance: object) -> None:
    """Objektum eltavolitasa a sessionbol, ha meg benne van.

    A SAVEPOINT visszaallitasa a kozben beszurt objektumot mar kiveszi a
    sessionbol, de ez nem minden esetben tortenik meg (pl. ha a hiba a flush
    elott keletkezik). Ez a fuggveny mindket esetben helyesen jar el.
    """
    if instance in session:
        session.expunge(instance)
