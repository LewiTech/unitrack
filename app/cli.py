"""Uzemeltetesi parancsok.

Futtatas:  `python -m app.cli <parancs>`

A parancsok szandekosan nem HTTP-vegpontok: a felhasznalo letrehozasa es a
mintaadat betoltese uzemeltetesi muvelet, aminek nincs helye a nyilvanos
felszinen. A Kubernetes-telepitesben ezek init- es egyszeri jobkent futnak.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import sys
from typing import Any

from sqlalchemy import select

from app.config import get_settings
from app.db import dispose_engine, get_session_factory
from app.models import (
    Course,
    CourseKind,
    CourseStatus,
    EventKind,
    MaterialType,
    Semester,
    User,
)
from app.observability import configure_logging, get_logger
from app.security import generate_token, hash_password
from app.services import courses as courses_service
from app.services import events as events_service
from app.services import materials as materials_service
from app.services import semesters as semesters_service

log = get_logger("cli")


async def cmd_bootstrap_user(args: argparse.Namespace) -> int:
    """A rendszer egyetlen felhasznalojanak letrehozasa vagy frissitese."""
    settings = get_settings()
    password_hash = args.password_hash or settings.owner_password_hash
    if args.password:
        password_hash = hash_password(args.password)
    if not password_hash:
        print(
            "HIBA: adj meg jelszot (--password) vagy hash-t "
            "(--password-hash / UNITRACK_OWNER_PASSWORD_HASH).",
            file=sys.stderr,
        )
        return 2

    email = (args.email or settings.owner_email).strip().lower()
    factory = get_session_factory(settings)
    async with factory() as session:
        existing = (
            await session.execute(select(User).where(User.email == email))
        ).scalar_one_or_none()
        if existing is not None:
            existing.password_hash = password_hash
            existing.display_name = args.display_name or existing.display_name
            await session.commit()
            print(f"A felhasznalo frissitve: {email}")
            return 0

        user = User(
            email=email,
            password_hash=password_hash,
            display_name=args.display_name or "Hallgato",
            ics_feed_token=generate_token(24),
        )
        session.add(user)
        await session.commit()
        print(f"A felhasznalo letrejott: {email}")
        print(f"ICS feed token: {user.ics_feed_token}")
    return 0


async def cmd_seed(args: argparse.Namespace) -> int:
    """Mintaadat: egy szemeszter, nehany targy, hataridok, anyagok.

    Idempotens: ha a szemeszter mar letezik, nem duplikal.
    """
    settings = get_settings()
    factory = get_session_factory(settings)
    today = dt.date.today()
    # A mintaszemeszter mindig tartalmazza a mai napot, igy a szarmaztatott
    # "aktiv szemeszter" logika is azonnal lathato.
    year = today.year if today.month >= 9 else today.year - 1
    code = f"{year}/{str(year + 1)[2:]}/{1 if today.month >= 9 else 2}"

    async with factory() as session:
        user = (await session.execute(select(User))).scalars().first()
        if user is None:
            print("HIBA: eloszor futtasd a bootstrap-user parancsot.", file=sys.stderr)
            return 2

        existing = (
            await session.execute(
                select(Semester).where(Semester.user_id == user.id, Semester.code == code)
            )
        ).scalar_one_or_none()
        if existing is not None and not args.force:
            print(f"A(z) {code} szemeszter mar letezik, nincs mit betolteni.")
            return 0

        semester = existing or await semesters_service.create_semester(
            session,
            user.id,
            code=code,
            start_date=dt.date(year, 9, 1) if today.month >= 9 else dt.date(year + 1, 2, 1),
            end_date=dt.date(year + 1, 1, 31) if today.month >= 9 else dt.date(year + 1, 6, 30),
            label="Mintaszemeszter",
        )
        await session.flush()

        samples: list[dict[str, Any]] = [
            {
                "code": "VIAUAC01",
                "title": "Felho es DevOps",
                "credits": 5,
                "kind": CourseKind.LECTURE,
                "instructor_name": "Dr. Minta Oktato",
                "status": CourseStatus.ACTIVE,
                "events": [("1. ZH", 12, EventKind.EXAM), ("Vizsga", 45, EventKind.EXAM)],
                "materials": [
                    (
                        "Tematika es kovetelmenyek",
                        MaterialType.LINK,
                        "https://example.test/tematika",
                    ),
                    ("1. eloadas felvetel", MaterialType.VIDEO, "https://example.test/video/1"),
                ],
            },
            {
                "code": "VIAUAC02",
                "title": "Felho es DevOps gyakorlat",
                "credits": 3,
                "kind": CourseKind.PRACTICE,
                "instructor_name": "Minta Gyakorlatvezeto",
                "status": CourseStatus.ACTIVE,
                "events": [("Projektmunka beadas", 14, EventKind.ASSIGNMENT_DUE)],
                "materials": [],
            },
            {
                "code": "VISZAB03",
                "title": "Szamitogep-halozatok",
                "credits": 4,
                "kind": CourseKind.LECTURE,
                "instructor_name": None,
                "status": CourseStatus.PLANNED,
                "events": [("2. ZH", 20, EventKind.EXAM)],
                "materials": [],
            },
        ]

        created = 0
        for sample in samples:
            found = (
                await session.execute(
                    select(Course).where(
                        Course.semester_id == semester.id, Course.code == sample["code"]
                    )
                )
            ).scalar_one_or_none()
            if found is not None:
                continue
            course = await courses_service.create_course(
                session,
                semester.id,
                code=str(sample["code"]),
                title=str(sample["title"]),
                credits=int(sample["credits"]),
                kind=sample["kind"],
                instructor_name=sample["instructor_name"],
                status=sample["status"],
            )
            created += 1
            for title, offset, kind in sample["events"]:
                await events_service.create_event(
                    session,
                    course.id,
                    title=title,
                    starts_at=dt.datetime.now(dt.UTC) + dt.timedelta(days=offset, hours=2),
                    kind=kind,
                    location="IB028" if kind is EventKind.EXAM else "Moodle feltoltes",
                )
            for title, material_type, url in sample["materials"]:
                await materials_service.create_material(
                    session,
                    course.id,
                    title=title,
                    material_type=material_type,
                    url=url,
                    source_label="Oktatoi honlap",
                )
        await session.commit()
        print(f"Mintaadat betoltve: {code} szemeszter, {created} uj targy.")
    return 0


async def cmd_hash_password(args: argparse.Namespace) -> int:
    print(hash_password(args.password))
    return 0


async def cmd_show_ics_token(args: argparse.Namespace) -> int:
    factory = get_session_factory(get_settings())
    async with factory() as session:
        user = (await session.execute(select(User))).scalars().first()
        if user is None:
            print("HIBA: nincs felhasznalo.", file=sys.stderr)
            return 2
        print(user.ics_feed_token)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli", description="UniTrack uzemeltetesi parancsok"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    bootstrap = sub.add_parser("bootstrap-user", help="A felhasznalo letrehozasa")
    bootstrap.add_argument("--email")
    bootstrap.add_argument("--password", help="Nyers jelszo (csak fejleszteshez)")
    bootstrap.add_argument("--password-hash", dest="password_hash")
    bootstrap.add_argument("--display-name", dest="display_name")
    bootstrap.set_defaults(func=cmd_bootstrap_user)

    seed = sub.add_parser("seed", help="Mintaadat betoltese")
    seed.add_argument("--force", action="store_true")
    seed.set_defaults(func=cmd_seed)

    hashcmd = sub.add_parser("hash-password", help="Argon2 hash eloallitasa")
    hashcmd.add_argument("password")
    hashcmd.set_defaults(func=cmd_hash_password)

    ics = sub.add_parser("show-ics-token", help="Az ICS feed tokenjenek kiirasa")
    ics.set_defaults(func=cmd_show_ics_token)
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_logging(get_settings())
    args = build_parser().parse_args(argv)

    async def run() -> int:
        try:
            result: int = await args.func(args)
            return result
        finally:
            await dispose_engine()

    return asyncio.run(run())


if __name__ == "__main__":
    raise SystemExit(main())
