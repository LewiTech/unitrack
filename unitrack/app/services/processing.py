"""A jegyzet-feldolgozo pipeline - a rendszer "erdemi kiegeszito feldolgozasa".

Hat lepes, mindegyik idempotens: ugyanaz a bemenet ugyanazt az eredmenyt adja,
es az ujrafuttatas nem duplikal semmit (a preview felulirodik).

  1. letoltes az objektumtarbol
  2. tipusfelismeres magic bajtokbol  -> eltereskor karanten
  3. oldalszam (PDF)
  4. szovegkivonat (PDF / Markdown)
  5. preview kep (WebP)
  6. eredmeny osszeallitasa

A hibaosztalyok dontik el az allapotatmenetet:
  * `QuarantineRequired`  -> T5 (karanten, vegallapot)
  * `PermanentFailure`    -> T7 (hibas, nincs tovabbi automatikus probalkozas)
  * `TransientFailure`    -> T6 (ujraprobalkozas backoff-fal)
  * `PreviewFailure`      -> T4 (reszben feldolgozott; a backfill ujraprobalja)
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.config import Settings
from app.observability import get_logger
from app.services.files import MARKDOWN_MIME, PDF_MIME, PNG_MIME, detect_mime
from app.storage import StorageError

log = get_logger(__name__)

EXTRACT_PAGE_LIMIT = 20
EXTRACT_CHAR_LIMIT = 200_000
PREVIEW_SIZE = (480, 320)
THUMBNAIL_SIZE = (480, 480)


class ProcessingFailure(Exception):
    """A pipeline hibainak ose."""

    error_class = "ProcessingFailure"
    user_message = "A feldolgozas nem sikerult."


class TransientFailure(ProcessingFailure):
    error_class = "TransientFailure"
    user_message = "A feldolgozas atmenetileg nem sikerult, automatikusan ujraprobaljuk."


class PermanentFailure(ProcessingFailure):
    error_class = "PermanentFailure"
    user_message = "A fajlt nem sikerult feldolgozni."


class QuarantineRequired(ProcessingFailure):
    error_class = "MimeMismatch"
    user_message = "A fajl tartalma nem egyezik a bejelentett tipussal."

    def __init__(self, message: str, detected_mime: str | None) -> None:
        super().__init__(message)
        self.detected_mime = detected_mime


class PreviewFailure(ProcessingFailure):
    error_class = "PreviewFailure"
    user_message = "Az elonezet nem keszult el, a jegyzet egyebkent hasznalhato."


@dataclass(slots=True)
class ProcessingResult:
    detected_mime: str
    page_count: int | None = None
    extracted_text: str | None = None
    preview: bytes | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def is_complete(self) -> bool:
        return self.preview is not None and not self.warnings


# --------------------------------------------------------------------------- #
#  2. lepes - tipusfelismeres
# --------------------------------------------------------------------------- #
def verify_type(data: bytes, declared_mime: str) -> str:
    detected = detect_mime(data)
    if detected is None:
        raise QuarantineRequired("A fajl tartalma nem ismerheto fel engedelyezett tipuskent.", None)
    if detected != declared_mime:
        # A markdown kulonleges eset: a PNG-kent bejelentett szoveg is gyanus,
        # de a markdownkent bejelentett sima szoveg nem.
        raise QuarantineRequired(
            f"A bejelentett tipus {declared_mime}, a tartalom alapjan {detected}.",
            detected,
        )
    return detected


# --------------------------------------------------------------------------- #
#  3-4. lepes - oldalszam es szoveg
# --------------------------------------------------------------------------- #
def read_pdf(data: bytes) -> tuple[int, str, list[str]]:
    """Oldalszam es szovegkivonat PDF-bol. Visszaadja a figyelmeztetéseket is."""
    warnings: list[str] = []
    try:
        reader = PdfReader(io.BytesIO(data))
    except PdfReadError as exc:
        raise PermanentFailure(f"A PDF szerkezete serult: {exc}") from exc

    if reader.is_encrypted:
        # Jelszavas PDF: az oldalszam meg kiolvashato, a szoveg nem.
        try:
            reader.decrypt("")
        except Exception:
            return len(reader.pages), "", ["A PDF jelszoval vedett, a szoveg nem kinyerheto."]

    page_count = len(reader.pages)
    chunks: list[str] = []
    for index, page in enumerate(reader.pages[:EXTRACT_PAGE_LIMIT]):
        try:
            chunks.append(page.extract_text() or "")
        except Exception as exc:
            warnings.append(f"A {index + 1}. oldal szovege nem kinyerheto.")
            log.info("pdf_oldal_kihagyva", page=index + 1, error=str(exc))
    if page_count > EXTRACT_PAGE_LIMIT:
        warnings.append(f"Csak az elso {EXTRACT_PAGE_LIMIT} oldal szovege kerult indexelesre.")

    text = "\n\n".join(chunk.strip() for chunk in chunks if chunk.strip())
    return page_count, text[:EXTRACT_CHAR_LIMIT], warnings


def read_markdown(data: bytes) -> str:
    try:
        return data.decode("utf-8")[:EXTRACT_CHAR_LIMIT]
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace")[:EXTRACT_CHAR_LIMIT]


# --------------------------------------------------------------------------- #
#  5. lepes - preview
# --------------------------------------------------------------------------- #
def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # nagyon regi Pillow
        return ImageFont.load_default()


def image_thumbnail(data: bytes) -> bytes:
    """PNG-bol valodi belyegkep."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            converted = image.convert("RGB")
            converted.thumbnail(THUMBNAIL_SIZE)
            buffer = io.BytesIO()
            converted.save(buffer, format="WEBP", quality=80, method=4)
            return buffer.getvalue()
    except Exception as exc:
        raise PreviewFailure(f"A kep nem nyithato meg: {exc}") from exc


def text_cover(title: str, subtitle: str, excerpt: str) -> bytes:
    """Szoveges dokumentumhoz boritokep.

    Nem PDF-renderelés: ahhoz Poppler vagy MuPDF kellene a kontenerkepbe.
    A kartya a cimet, a tipust es a szoveg elejet mutatja - a listaban ez
    pontosan annyi informaciot ad, amennyi a felismereshez kell.
    """
    try:
        width, height = PREVIEW_SIZE
        image = Image.new("RGB", (width, height), "#f7f7f5")
        draw = ImageDraw.Draw(image)

        draw.rectangle([0, 0, width, 6], fill="#2f5d50")
        draw.text((24, 28), title[:48], font=_font(26), fill="#1a1a18")
        draw.text((24, 66), subtitle[:60], font=_font(15), fill="#6b6b66")

        y = 108
        for line in _wrap(excerpt, 58)[:7]:
            draw.text((24, y), line, font=_font(14), fill="#3c3c38")
            y += 22

        buffer = io.BytesIO()
        image.save(buffer, format="WEBP", quality=80, method=4)
        return buffer.getvalue()
    except Exception as exc:
        raise PreviewFailure(f"Az elonezet nem keszult el: {exc}") from exc


def _wrap(text: str, width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in (text or "").splitlines():
        words = paragraph.split()
        if not words:
            continue
        current = words[0]
        for word in words[1:]:
            if len(current) + 1 + len(word) <= width:
                current = f"{current} {word}"
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines or ["(nincs kinyerheto szoveg)"]


# --------------------------------------------------------------------------- #
#  A teljes pipeline
# --------------------------------------------------------------------------- #
def process_note_bytes(
    data: bytes,
    *,
    declared_mime: str,
    title: str,
    settings: Settings,
) -> ProcessingResult:
    """A feldolgozas tiszta (I/O nelkuli) magja - egysegtesztelheto."""
    if settings.fault_active("note_extract_fail"):
        raise TransientFailure("Injektalt szovegkinyeresi hiba.")

    detected = verify_type(data, declared_mime)
    result = ProcessingResult(detected_mime=detected)

    if detected == PDF_MIME:
        page_count, text, warnings = read_pdf(data)
        result.page_count = page_count
        result.extracted_text = text or None
        result.warnings.extend(warnings)
    elif detected == MARKDOWN_MIME:
        result.extracted_text = read_markdown(data) or None
    elif detected == PNG_MIME:
        result.extracted_text = None

    try:
        if settings.fault_active("note_preview_fail"):
            raise PreviewFailure("Injektalt elonezet-hiba.")
        if detected == PNG_MIME:
            result.preview = image_thumbnail(data)
        else:
            subtitle = "PDF dokumentum" if detected == PDF_MIME else "Markdown jegyzet"
            if result.page_count:
                subtitle = f"{subtitle} - {result.page_count} oldal"
            result.preview = text_cover(title, subtitle, result.extracted_text or "")
    except PreviewFailure as exc:
        # A preview opcionalis: a jegyzet tovabbra is hasznalhato (T4 -> partial).
        result.warnings.append(exc.user_message)
        log.info("elonezet_kimaradt", error=str(exc))

    return result


def wrap_storage_error(exc: StorageError) -> TransientFailure:
    """Az objektumtar hibaja mindig atmeneti: a kovetkezo probalkozas sikerulhet."""
    return TransientFailure(f"A fajltarolo nem elerheto: {exc}")
