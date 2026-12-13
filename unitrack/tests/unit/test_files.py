"""A bemeneti kapu egysegtesztjei.

Ez a reteg dont arrol, mi kerul be egyaltalan a rendszerbe, ezert a hataresetek
(ures fajl, hamis kiterjesztes, tipuselteres) itt kapnak kulon tesztet.
"""

from __future__ import annotations

import pytest

from app.errors import PayloadTooLargeError, UnsupportedMediaTypeError
from app.services.files import (
    MARKDOWN_MIME,
    PDF_MIME,
    PNG_MIME,
    detect_mime,
    inspect_upload,
    normalize_declared_mime,
    title_from_filename,
)

PDF_BYTES = b"%PDF-1.7\n1 0 obj\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
MD_BYTES = b"# Halozatok\n\nDNS es TLS alapok.\n"

pytestmark = pytest.mark.unit


class TestDetectMime:
    @pytest.mark.parametrize(
        ("data", "expected"),
        [
            (PDF_BYTES, PDF_MIME),
            (PNG_BYTES, PNG_MIME),
            (MD_BYTES, MARKDOWN_MIME),
            (b"sima szoveg ekezettel: arvizturo", MARKDOWN_MIME),
        ],
    )
    def test_felismeri_az_engedelyezett_tipusokat(self, data: bytes, expected: str) -> None:
        assert detect_mime(data) == expected

    @pytest.mark.parametrize(
        "data",
        [
            b"MZ\x90\x00\x03",  # Windows futtathato
            b"\x7fELF\x02\x01\x01",  # Linux futtathato
            b"PK\x03\x04\x14\x00",  # ZIP / Office
            b"\x00\x01\x02\x03\x04",  # binaris szemet
            b"",  # ures
        ],
    )
    def test_elutasitja_a_tobbit(self, data: bytes) -> None:
        assert detect_mime(data) is None

    def test_a_nullbajt_kizarja_a_szoveget(self) -> None:
        assert detect_mime(b"ez szoveg\x00de nullbajttal") is None


class TestNormalizeDeclaredMime:
    @pytest.mark.parametrize(
        ("declared", "filename", "expected"),
        [
            ("application/pdf", "a.pdf", PDF_MIME),
            ("application/pdf; charset=binary", "a.pdf", PDF_MIME),
            ("APPLICATION/PDF", "a.pdf", PDF_MIME),
            ("text/plain", "jegyzet.md", MARKDOWN_MIME),
            ("text/x-markdown", "jegyzet.md", MARKDOWN_MIME),
            # A bongeszo nem ismerte fel: a kiterjesztes dont.
            ("application/octet-stream", "eloadas.pdf", PDF_MIME),
            ("application/octet-stream", "abra.png", PNG_MIME),
            (None, "jegyzet.md", MARKDOWN_MIME),
        ],
    )
    def test_normalizalas(self, declared: str | None, filename: str, expected: str) -> None:
        assert normalize_declared_mime(declared, filename) == expected


class TestInspectUpload:
    def test_sikeres_vizsgalat(self) -> None:
        result = inspect_upload(
            PDF_BYTES, filename="Halozatok.pdf", declared_mime=PDF_MIME, max_bytes=1024
        )
        assert result.declared_mime == PDF_MIME
        assert result.detected_mime == PDF_MIME
        assert result.mime_matches is True
        assert result.extension == ".pdf"
        assert len(result.checksum_sha256) == 64

    def test_checksum_determinisztikus(self) -> None:
        first = inspect_upload(PDF_BYTES, filename="a.pdf", declared_mime=PDF_MIME, max_bytes=1024)
        second = inspect_upload(
            PDF_BYTES, filename="MAS_NEV.pdf", declared_mime=PDF_MIME, max_bytes=1024
        )
        # A duplikatumszures a tartalmon alapul, nem a fajlnevn.
        assert first.checksum_sha256 == second.checksum_sha256

    def test_tipuselteres_nem_itt_bukik_el(self) -> None:
        """A bejelentett tipus elfogadott; az eltérést a worker szuri (karanten).

        Ez tudatos: a feltoltes ne blokkoljon a tartalom elemzesen, de a
        feldolgozas ne engedje at a hamis tipust.
        """
        result = inspect_upload(
            PNG_BYTES, filename="hamis.pdf", declared_mime=PDF_MIME, max_bytes=1024
        )
        assert result.declared_mime == PDF_MIME
        assert result.detected_mime == PNG_MIME
        assert result.mime_matches is False

    def test_ures_fajl(self) -> None:
        with pytest.raises(UnsupportedMediaTypeError):
            inspect_upload(b"", filename="a.pdf", declared_mime=PDF_MIME, max_bytes=1024)

    def test_tul_nagy_fajl(self) -> None:
        with pytest.raises(PayloadTooLargeError) as excinfo:
            inspect_upload(b"x" * 2048, filename="a.pdf", declared_mime=PDF_MIME, max_bytes=1024)
        assert "MB" in str(excinfo.value)

    @pytest.mark.parametrize(
        ("declared", "filename"),
        [
            ("application/x-dosexec", "v.exe"),
            ("application/zip", "a.zip"),
            ("video/mp4", "eloadas.mp4"),
        ],
    )
    def test_nem_engedelyezett_tipus(self, declared: str, filename: str) -> None:
        with pytest.raises(UnsupportedMediaTypeError):
            inspect_upload(
                b"akarmi" * 10, filename=filename, declared_mime=declared, max_bytes=10_000
            )


class TestTitleFromFilename:
    @pytest.mark.parametrize(
        ("filename", "expected"),
        [
            ("Halozatok_1_eloadas.pdf", "Halozatok 1 eloadas"),
            ("jegyzet.md", "jegyzet"),
            ("/etc/passwd", "passwd"),
            ("..\\..\\windows\\system32", "system32"),
            ("", "Jegyzet"),
            ("   ", "Jegyzet"),
        ],
    )
    def test_cim_eloallitasa(self, filename: str, expected: str) -> None:
        assert title_from_filename(filename) == expected
