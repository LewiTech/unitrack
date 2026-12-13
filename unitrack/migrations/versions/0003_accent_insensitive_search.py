"""ekezetfuggetlen magyar kereses

Ket valodi problemat javit, amire a mukodo rendszer vilagitott ra:

1. **Ekezetek.** A hallgato hol "halozat"-ot, hol "halozat"-ot ir (es a PDF-bol
   kinyert szoveg is lehet ekezetes vagy sem). A `hungarian` szotar ezeket
   kulon szonak tekinti. Megoldas: sajat szovegkereso konfiguracio
   (`hu_unaccent`), ami a szotovezes ELOTT lefuttatja az `unaccent`-et.

2. **A szotovezes aszimmetriaja.** A `hungarian` szotar a "halozatok" szot
   `halozat`-ra, a kereskent beirt "halozat"-ot viszont `haloz`-ra vezeti -
   igy az egyes szamu kereses nem talalja meg a tobbes szamu szoveget. Ezt a
   kereso oldalon prefix-illesztessel oldjuk meg (`'haloz':*`), lasd
   `app/services/search.py`.

Revision ID: 0003_accent_search
Revises: 0002_search_vector
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003_accent_search"
down_revision: str | None = "0002_search_vector"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEARCH_CONFIG = "hu_unaccent"


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    op.execute(f"DROP TEXT SEARCH CONFIGURATION IF EXISTS {SEARCH_CONFIG}")
    op.execute(
        f"CREATE TEXT SEARCH CONFIGURATION {SEARCH_CONFIG} (COPY = hungarian)"
    )
    op.execute(
        f"""
        ALTER TEXT SEARCH CONFIGURATION {SEARCH_CONFIG}
        ALTER MAPPING FOR hword, hword_part, word
        WITH unaccent, hungarian_stem
        """
    )

    # A trigger ujraepitese az uj konfiguracioval.
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION note_search_vector_update()
        RETURNS trigger AS $$
        BEGIN
            NEW.search_vector :=
                setweight(
                    to_tsvector('{SEARCH_CONFIG}', coalesce(NEW.title, '')), 'A'
                ) ||
                setweight(
                    to_tsvector('{SEARCH_CONFIG}', coalesce(NEW.extracted_text, '')), 'B'
                );
            RETURN NEW;
        END
        $$ LANGUAGE plpgsql;
        """
    )
    # A mar indexelt jegyzetek vektoranak ujraepitese, hogy a kereses
    # egysegesen mukodjon a regi es az uj rekordokon.
    op.execute("UPDATE note SET title = title")


def downgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION note_search_vector_update()
        RETURNS trigger AS $$
        BEGIN
            NEW.search_vector :=
                setweight(to_tsvector('hungarian', coalesce(NEW.title, '')), 'A') ||
                setweight(
                    to_tsvector('hungarian', coalesce(NEW.extracted_text, '')), 'B'
                );
            RETURN NEW;
        END
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute("UPDATE note SET title = title")
    op.execute(f"DROP TEXT SEARCH CONFIGURATION IF EXISTS {SEARCH_CONFIG}")
    # Az `unaccent` kiterjesztest szandekosan nem toroljuk: mas is hasznalhatja,
    # es a letezese onmagaban nem valtoztat a viselkedesen.
