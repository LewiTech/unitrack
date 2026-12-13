"""Full-text kereses a jegyzetek kinyert szovegeben.

A keresesi logika teljesen az adatbazisban van: nincs kulso keresomotor, amit
uzemeltetni kene. Ket, mukodes kozben felfedezett problemat kell kezelni:

**Ekezetek.** A hallgato hol ekezettel, hol anelkul ir, es a PDF-bol kinyert
szoveg is lehet barmelyik. Ezert a `hu_unaccent` szovegkereso konfiguracio
(0003-as migracio) a szotovezes elott ekezetmentesit.

**A szotovezes aszimmetriaja.** A magyar szotar a dokumentumban levo
"halozatok"-at `halozat`-ra, a kereskent beirt "halozat"-ot viszont `haloz`-ra
vezeti, igy a ket alak nem talalkozna. Ezert a keresesi kifejezes minden
lexemejet **prefixkent** illesztjuk (`'haloz':*`). Ez egyben a gepeles kozbeni
kereseshez (H9) is a helyes viselkedes: a reszben beirt szo is talal.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Text, cast, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Course, Note, NoteStatus, Semester

SEARCH_CONFIG = "hu_unaccent"
MAX_RESULTS = 50
MIN_QUERY_LENGTH = 2
HEADLINE_OPTIONS = (
    "StartSel=<mark>, StopSel=</mark>, MaxWords=24, MinWords=10, "
    "ShortWord=3, MaxFragments=2, FragmentDelimiter= &hellip; "
)
# A lexemek vegere `:*` kerul: 'haloz' -> 'haloz':*
_PREFIX_PATTERN = r"'(\s|$)"
_PREFIX_REPLACEMENT = r"':*\1"
_WORD_RE = re.compile(r"\w", re.UNICODE)


@dataclass(slots=True)
class SearchHit:
    note: Note
    course: Course
    headline: str
    rank: float


def _prefix_tsquery(query: str) -> Any:
    """Prefix-illeszto tsquery a felhasznaloi szovegbol.

    A `websearch_to_tsquery` kezeli az idezojeleket es a logikai operatorokat,
    utana a lexemeket prefixre nyitjuk. Ures kifejezesnel a `to_tsquery` hibat
    adna, ezert a hivo oldalon ellenorizzuk a bemenetet.
    """
    normalized = cast(func.websearch_to_tsquery(SEARCH_CONFIG, query), Text)
    with_prefix = func.regexp_replace(normalized, _PREFIX_PATTERN, _PREFIX_REPLACEMENT, "g")
    return func.to_tsquery(SEARCH_CONFIG, with_prefix)


async def search_notes(
    session: AsyncSession, user_id: uuid.UUID, query: str, *, limit: int = MAX_RESULTS
) -> list[SearchHit]:
    cleaned = (query or "").strip()
    if len(cleaned) < MIN_QUERY_LENGTH or not _WORD_RE.search(cleaned):
        # Ures vagy csak irasjelekbol allo kifejezes: a `to_tsquery` hibat adna.
        return []

    tsquery = _prefix_tsquery(cleaned)
    headline = func.ts_headline(
        SEARCH_CONFIG,
        func.coalesce(Note.text_excerpt, Note.title),
        tsquery,
        text(f"'{HEADLINE_OPTIONS}'"),
    )
    rank = func.ts_rank(Note.search_vector, tsquery)

    result = await session.execute(
        select(Note, Course, headline, rank)
        .join(Course, Course.id == Note.course_id)
        .join(Semester, Semester.id == Course.semester_id)
        .where(
            Semester.user_id == user_id,
            Note.processing_status.in_([NoteStatus.READY, NoteStatus.PARTIAL]),
            Note.search_vector.op("@@")(tsquery),
        )
        .order_by(rank.desc(), Note.created_at.desc())
        .limit(limit)
    )
    return [
        SearchHit(note=note, course=course, headline=snippet or "", rank=float(score or 0))
        for note, course, snippet, score in result.all()
    ]
