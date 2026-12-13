"""Fajlvalidalas: magic-byte alapu tipusfelismeres, checksum, meretkapu.

Miert nem `libmagic`? Harom engedelyezett tipus van, es ezek mindegyike
egyertelmuen felismerheto nehany bajtbol. Egy rendszerszintu konyvtar
(`libmagic1`) hozzaadasa a kontenerkephez novelne a serulekenysegi
felszinet es a kep meretet olyan kepessegert, amire itt nincs szukseg.

FONTOS: ez **tipusellenorzes, nem virusellenorzes**. A kulonbseget a
`docs/ai-usage.md` rogziti: valodi virusszures ClamAV
sidecarral tortenne, az a P2 korben van. A `quarantined` allapot igy a
bejelentett es a felismert tipus eltereset jelenti.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from app.errors import PayloadTooLargeError, UnsupportedMediaTypeError

PDF_MIME = "application/pdf"
PNG_MIME = "image/png"
MARKDOWN_MIME = "text/markdown"

ALLOWED_MIME_TYPES: frozenset[str] = frozenset({PDF_MIME, PNG_MIME, MARKDOWN_MIME})

EXTENSION_BY_MIME: dict[str, str] = {
    PDF_MIME: ".pdf",
    PNG_MIME: ".png",
    MARKDOWN_MIME: ".md",
}

# A bongeszok a markdownt tobbfelekeppen jelentik be.
MIME_ALIASES: dict[str, str] = {
    "text/x-markdown": MARKDOWN_MIME,
    "text/plain": MARKDOWN_MIME,
    "application/octet-stream": "",  # ismeretlen: a kiterjesztes dont
}

_PDF_MAGIC = b"%PDF-"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_CONTROL_CHARS = bytes(range(0, 9)) + bytes(range(14, 32))


@dataclass(frozen=True, slots=True)
class FileInspection:
    """Egy feltoltott fajl vizsgalatanak eredmenye."""

    declared_mime: str
    detected_mime: str | None
    size_bytes: int
    checksum_sha256: str
    extension: str

    @property
    def mime_matches(self) -> bool:
        """Egyezik-e a bejelentett es a felismert tipus."""
        return self.detected_mime is not None and self.detected_mime == self.declared_mime


def normalize_declared_mime(declared: str | None, filename: str) -> str:
    """A bongeszo altal kuldott tipus normalizalasa, szukseg eseten a kiterjesztesbol."""
    raw = (declared or "").split(";")[0].strip().lower()
    mapped = MIME_ALIASES.get(raw, raw)
    if mapped:
        return mapped
    lowered = filename.lower()
    for mime, ext in EXTENSION_BY_MIME.items():
        if lowered.endswith(ext):
            return mime
    return raw


def detect_mime(data: bytes) -> str | None:
    """Tipusfelismeres a tartalom elso bajtjaibol."""
    if data.startswith(_PDF_MAGIC):
        return PDF_MIME
    if data.startswith(_PNG_MAGIC):
        return PNG_MIME
    if _looks_like_text(data):
        return MARKDOWN_MIME
    return None


def _looks_like_text(data: bytes) -> bool:
    """UTF-8 szoveg vezerlokarakterek nelkul: markdownnak tekintjuk."""
    sample = data[:8192]
    if not sample:
        return False
    if b"\x00" in sample:
        return False
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError:
        # A tobbbajtos karakter a minta szelen elvaghatott: toleralunk.
        try:
            sample[:-4].decode("utf-8")
        except UnicodeDecodeError:
            return False
    control_count = sum(1 for byte in sample if byte in _CONTROL_CHARS)
    return control_count / len(sample) < 0.01


def safe_extension(mime: str, filename: str) -> str:
    """A tarolasi kulcshoz hasznalt kiterjesztes - sosem a felhasznaloi szovegbol."""
    return EXTENSION_BY_MIME.get(mime, "")


def inspect_upload(
    data: bytes,
    *,
    filename: str,
    declared_mime: str | None,
    max_bytes: int,
) -> FileInspection:
    """Teljes bemeneti kapu: meret, bejelentett tipus, tartalom, checksum."""
    size = len(data)
    if size == 0:
        raise UnsupportedMediaTypeError("A feltoltott fajl ures.")
    if size > max_bytes:
        raise PayloadTooLargeError(
            f"A fajl {size / 1_048_576:.1f} MB, a felso korlat {max_bytes / 1_048_576:.0f} MB."
        )

    declared = normalize_declared_mime(declared_mime, filename)
    if declared not in ALLOWED_MIME_TYPES:
        raise UnsupportedMediaTypeError(
            "Csak PDF, PNG es Markdown fajlt lehet feltolteni."
            f" A kapott tipus: {declared or 'ismeretlen'}."
        )

    return FileInspection(
        declared_mime=declared,
        detected_mime=detect_mime(data),
        size_bytes=size,
        checksum_sha256=hashlib.sha256(data).hexdigest(),
        extension=safe_extension(declared, filename),
    )


_TITLE_CLEAN = re.compile(r"\.[A-Za-z0-9]{1,8}$")


def title_from_filename(filename: str) -> str:
    """A jegyzet alapertelmezett cime: fajlnev kiterjesztes nelkul."""
    base = filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].strip()
    cleaned = _TITLE_CLEAN.sub("", base).replace("_", " ").strip()
    return (cleaned or "Jegyzet")[:300]
