"""
Background processing, run by the WORKER container (`python manage.py run_worker`).

For each queued job the worker opens the stored file and:
  * extracts its text (PDF via pypdf; Word, Excel and PowerPoint by reading
    the XML inside the Office zip; plain text and CSV directly), which makes
    "search inside documents" possible;
  * renders a thumbnail (first PDF page via pypdfium2, or a scaled-down image
    via Pillow) for the record list and preview pane.

The web container never does this work, so uploads return immediately.
"""
import hashlib
import io
import logging
import re
import socket
import zipfile
from xml.etree import ElementTree

from django.utils import timezone

from . import events
from .events import Event, EventBus, get_event_bus
from .models import Document, Job
from .repositories import DocumentRepository, JobRepository, DjangoJobRepository, document_repository

log = logging.getLogger("filed.worker")

MAX_TEXT_CHARS = 200_000          # plenty for search; keeps rows small
THUMB_WIDTH = 360                 # px; shown at ~180px, so sharp on high-DPI screens
OFFICE_TEXT_PARTS = {
    ".docx": (r"word/document\.xml$", "t"),
    ".pptx": (r"ppt/slides/slide\d+\.xml$", "t"),
    ".xlsx": (r"xl/sharedStrings\.xml$", "t"),
}


class ProcessingResult:
    def __init__(self, text: str = "", pages: int | None = None, thumbnail: bytes | None = None, note: str = ""):
        self.text, self.pages, self.thumbnail, self.note = text, pages, thumbnail, note


# --- Extractors -------------------------------------------------------------
def _clean(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()[:MAX_TEXT_CHARS]


def _pdf(data: bytes) -> ProcessingResult:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = len(reader.pages)
    text = "\n\n".join((page.extract_text() or "") for page in reader.pages[:200])
    thumb = None
    try:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(data)
        page = pdf[0]
        scale = THUMB_WIDTH / page.get_width()
        thumb = _png(page.render(scale=scale).to_pil())
        pdf.close()
    except Exception as exc:  # noqa: BLE001 - a missing thumbnail is not fatal
        log.warning("thumbnail failed: %s", exc)
    return ProcessingResult(_clean(text), pages, thumb, f"{pages} page{'s' if pages != 1 else ''}")


def _office(data: bytes, extension: str) -> ProcessingResult:
    pattern, tag = OFFICE_TEXT_PARTS[extension]
    parts = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = sorted((n for n in archive.namelist() if re.search(pattern, n)), key=_natural)
        for name in names:
            root = ElementTree.fromstring(archive.read(name))
            paragraphs = []
            for para in root.iter():
                if para.tag.endswith("}p") or para.tag.endswith("}si"):
                    words = "".join(node.text or "" for node in para.iter() if node.tag.endswith("}" + tag))
                    if words:
                        paragraphs.append(words)
            parts.append("\n".join(paragraphs))
    unit = {".pptx": "slide", ".xlsx": "sheet text block", ".docx": "section"}[extension]
    count = len(names) if extension == ".pptx" else None
    note = f"{count} {unit}{'s' if count != 1 else ''}" if count else "text read"
    return ProcessingResult(_clean("\n\n".join(parts)), count, None, note)


def _natural(name: str):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", name)]


def _plain(data: bytes) -> ProcessingResult:
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    lines = text.count("\n") + 1
    return ProcessingResult(_clean(text), None, None, f"{lines} line{'s' if lines != 1 else ''}")


def _image(data: bytes) -> ProcessingResult:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as img:
        width, height = img.size
        img.seek(0)
        frame = img.convert("RGBA") if img.mode in ("P", "LA", "RGBA") else img.convert("RGB")
        frame.thumbnail((THUMB_WIDTH * 2, THUMB_WIDTH * 2))
        return ProcessingResult("", None, _png(frame), f"{width} × {height} px")


def _png(image) -> bytes:
    from PIL import Image

    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGB")
    if image.width > THUMB_WIDTH * 2:
        ratio = THUMB_WIDTH * 2 / image.width
        image = image.resize((THUMB_WIDTH * 2, int(image.height * ratio)), Image.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()


def extract(data: bytes, extension: str) -> ProcessingResult:
    if extension == ".pdf":
        return _pdf(data)
    if extension in OFFICE_TEXT_PARTS:
        return _office(data, extension)
    if extension in (".txt", ".csv"):
        return _plain(data)
    if extension in (".png", ".jpg", ".jpeg", ".gif"):
        return _image(data)
    return ProcessingResult(note="stored as is (no text to read)")


# --- The processor ----------------------------------------------------------
class DocumentProcessor:
    """Takes jobs off the queue and processes them. Used by run_worker and the tests."""

    def __init__(
        self,
        documents: DocumentRepository | None = None,
        jobs: JobRepository | None = None,
        bus: EventBus | None = None,
        name: str | None = None,
    ):
        self.documents = documents or document_repository()
        self.jobs = jobs or DjangoJobRepository()
        self.bus = bus or get_event_bus()
        self.name = name or socket.gethostname()

    def run_once(self) -> Job | None:
        """Process the next queued job, if any. Returns it, or None when the queue is empty."""
        job = self.jobs.claim_next(self.name)
        if job is None:
            return None
        document = self.documents.get_by_id(job.document_id, include_trashed=True)
        if document is None:
            self.jobs.fail(job, "record no longer exists")
            return job
        started = timezone.now()
        try:
            result = self.process(document)
        except Exception as exc:  # noqa: BLE001 - any unreadable file is reported, not fatal
            message = f"{type(exc).__name__}: {exc}"[:255]
            document.status = Document.Status.FAILED
            document.processing_error = message
            document.processed_at = timezone.now()
            self.documents.save_processing(document)
            self.jobs.fail(job, message)
            self.bus.publish(Event.for_document(events.PROCESSING_FAILED, document,
                                                f"Couldn't read the file ({type(exc).__name__})", actor=self.name))
            log.warning("[%s] %s failed: %s", self.name, document.ref, message)
            return job

        seconds = (timezone.now() - started).total_seconds()
        self.jobs.complete(job)
        words = len(result.text.split())
        found = f"{words:,} words" if words else "no text"
        thumb = ", thumbnail made" if result.thumbnail else ""
        self.bus.publish(Event.for_document(
            events.PROCESSING_DONE, document,
            f"Read by the worker: {result.note}, {found}{thumb} ({seconds:.1f}s)", actor=self.name,
        ))
        log.info("[%s] %s processed: %s, %s%s in %.2fs", self.name, document.ref, result.note, found, thumb, seconds)
        return job

    def process(self, document: Document) -> ProcessingResult:
        with document.file.open("rb") as handle:
            data = handle.read()
        if not document.checksum:  # records filed before checksums existed
            document.checksum = hashlib.sha256(data).hexdigest()
        result = extract(data, document.extension)
        document.extracted_text = result.text
        document.page_count = result.pages
        document.status = Document.Status.READY
        document.processing_error = ""
        document.processed_at = timezone.now()
        self.documents.save_processing(document)
        if result.thumbnail:
            self.documents.attach_thumbnail(document, f"{document.ref.lower()}-v{document.version}.png", result.thumbnail)
        return result
