"""jegyzet full-text kereses: tsvector trigger

A `note.search_vector` nem alkalmazaskodbol, hanem adatbazis-triggerbol
frissul. Indoklas: a vektor igy akkor is konzisztens marad, ha a rekordot a
worker, az API vagy egy kezi javito lekerdezes irja - harom helyen nem kell
ugyanazt a logikat ismetelni.

A `hungarian` szotar a magyar toveket is kezeli ("halozatok" ~ "halozat").

Revision ID: 0002_search_vector
Revises: 0001_initial
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_search_vector"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION note_search_vector_update()
        RETURNS trigger AS $$
        BEGIN
            -- A cim nagyobb sullyal (A) szerepel, mint a kinyert szoveg (B).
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
    op.execute(
        """
        CREATE TRIGGER trg_note_search_vector
        BEFORE INSERT OR UPDATE OF title, extracted_text ON note
        FOR EACH ROW EXECUTE FUNCTION note_search_vector_update();
        """
    )
    # Visszamenoleg is: a mar letezo sorok vektora allitodjon elo.
    op.execute("UPDATE note SET title = title;")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_note_search_vector ON note;")
    op.execute("DROP FUNCTION IF EXISTS note_search_vector_update();")
