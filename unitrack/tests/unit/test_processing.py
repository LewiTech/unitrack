"""A feldolgozo pipeline egysegtesztjei.

A pipeline magja (`process_note_bytes`) szandekosan I/O-mentes, hogy pontosan
ezek a tesztek legyenek lehetsegesek: minden hibaag es minden allapotkimenet
determinisztikusan eloallithato.
"""

from __future__ import annotations

import io

import pytest
from PIL import Image
from pypdf import PdfWriter

from app.config import Settings
from app.services.processing import (
    PermanentFailure,
    PreviewFailure,
    QuarantineRequired,
    TransientFailure,
    image_thumbnail,
    process_note_bytes,
    read_markdown,
    read_pdf,
    text_cover,
    verify_type,
)

pytestmark = pytest.mark.unit


def make_pdf(pages: int = 1, title: str = "teszt") -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=280)
    writer.add_metadata({"/Title": title})
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def make_png(width: int = 800, height: int = 600) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "#336699").save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def plain_settings() -> Settings:
    return Settings(fault_inject="")


class TestVerifyType:
    def test_egyezo_tipus(self) -> None:
        assert verify_type(make_pdf(), "application/pdf") == "application/pdf"

    def test_eltero_tipus_karantent_kiv(self) -> None:
        with pytest.raises(QuarantineRequired) as excinfo:
            verify_type(make_png(), "application/pdf")
        assert excinfo.value.detected_mime == "image/png"
        assert excinfo.value.error_class == "MimeMismatch"

    def test_felismerhetetlen_tartalom(self) -> None:
        with pytest.raises(QuarantineRequired) as excinfo:
            verify_type(b"\x00\x01\x02binaris", "application/pdf")
        assert excinfo.value.detected_mime is None


class TestReadPdf:
    def test_oldalszam(self) -> None:
        page_count, _text, warnings = read_pdf(make_pdf(pages=5))
        assert page_count == 5
        assert warnings == []

    def test_oldalkorlat_figyelmeztetest_ad(self) -> None:
        page_count, _text, warnings = read_pdf(make_pdf(pages=25))
        assert page_count == 25
        assert any("20 oldal" in item for item in warnings)

    def test_serult_pdf_vegleges_hiba(self) -> None:
        with pytest.raises(PermanentFailure):
            read_pdf(b"%PDF-1.4\nez nem egy ervenyes pdf szerkezet")


class TestReadMarkdown:
    def test_ekezetes_szoveg(self) -> None:
        assert "árvíztűrő" in read_markdown("# Teszt\n\nárvíztűrő tükörfúrógép".encode())

    def test_hibas_kodolas_nem_bukik_el(self) -> None:
        assert read_markdown(b"\xff\xfe sima") != ""


class TestPreview:
    def test_png_belyegkep_kisebb_mint_az_eredeti(self) -> None:
        original = make_png(1600, 1200)
        thumbnail = image_thumbnail(original)
        assert len(thumbnail) < len(original)
        with Image.open(io.BytesIO(thumbnail)) as image:
            assert image.format == "WEBP"
            assert max(image.size) <= 480

    def test_serult_kep_preview_hibat_ad(self) -> None:
        with pytest.raises(PreviewFailure):
            image_thumbnail(b"\x89PNG\r\n\x1a\n" + b"\x00" * 10)

    def test_szoveges_borito(self) -> None:
        data = text_cover("Halozatok", "PDF - 12 oldal", "DNS, TLS, reverse proxy")
        with Image.open(io.BytesIO(data)) as image:
            assert image.format == "WEBP"
            assert image.size == (480, 320)


class TestPipeline:
    def test_pdf_teljes_feldolgozas(self, plain_settings: Settings) -> None:
        result = process_note_bytes(
            make_pdf(pages=3),
            declared_mime="application/pdf",
            title="Halozatok",
            settings=plain_settings,
        )
        assert result.detected_mime == "application/pdf"
        assert result.page_count == 3
        assert result.preview is not None
        assert result.warnings == []
        assert result.is_complete is True

    def test_markdown_szoveget_nyer_ki(self, plain_settings: Settings) -> None:
        result = process_note_bytes(
            b"# Cim\n\nDNS nevfeloldas",
            declared_mime="text/markdown",
            title="Jegyzet",
            settings=plain_settings,
        )
        assert result.extracted_text is not None
        assert "DNS" in result.extracted_text
        assert result.page_count is None
        assert result.is_complete is True

    def test_png_nem_nyer_ki_szoveget(self, plain_settings: Settings) -> None:
        result = process_note_bytes(
            make_png(), declared_mime="image/png", title="Abra", settings=plain_settings
        )
        assert result.extracted_text is None
        assert result.preview is not None

    def test_idempotens(self, plain_settings: Settings) -> None:
        """Ugyanaz a bemenet ugyanazt az eredmenyt adja - ez a backfill feltetele."""
        data = make_pdf(pages=2)
        first = process_note_bytes(
            data, declared_mime="application/pdf", title="A", settings=plain_settings
        )
        second = process_note_bytes(
            data, declared_mime="application/pdf", title="A", settings=plain_settings
        )
        assert first.page_count == second.page_count
        assert first.extracted_text == second.extracted_text
        assert first.preview == second.preview

    def test_injektalt_szovegkinyeresi_hiba_atmeneti(self) -> None:
        with pytest.raises(TransientFailure):
            process_note_bytes(
                make_pdf(),
                declared_mime="application/pdf",
                title="A",
                settings=Settings(fault_inject="note_extract_fail"),
            )

    def test_injektalt_preview_hiba_reszleges_eredmenyt_ad(self) -> None:
        """A preview opcionalis lepes: a jegyzet hasznalhato marad (T4 -> partial)."""
        result = process_note_bytes(
            make_pdf(pages=4),
            declared_mime="application/pdf",
            title="A",
            settings=Settings(fault_inject="note_preview_fail"),
        )
        assert result.page_count == 4
        assert result.preview is None
        assert result.warnings != []
        assert result.is_complete is False

    def test_tipuselteres_karantent_kiv(self, plain_settings: Settings) -> None:
        with pytest.raises(QuarantineRequired):
            process_note_bytes(
                make_png(),
                declared_mime="application/pdf",
                title="hamis",
                settings=plain_settings,
            )
