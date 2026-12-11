"""
Tests.

1. Service tests use IN-MEMORY repositories and an in-memory event bus: the
   same DocumentService runs with no database at all. This is the practical
   proof of the Repository pattern (business logic depends on interfaces, not
   on PostgreSQL) and of the Observer pattern (the service only publishes).
2. Integration tests run the real stack (views -> services -> Django
   repositories -> database -> observers -> worker) through Django's test client.

Run:  docker compose exec web python manage.py test
"""
import io
import shutil
import tempfile
import zipfile
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import events
from .events import EventBus
from .models import Activity, Category, Document, DocumentVersion, Job
from .observers import ActivityLogger, ProcessingScheduler
from .processing import DocumentProcessor, extract
from .repositories import (
    SORT_OPTIONS,
    ActivityRepository,
    CategoryRepository,
    DocumentRepository,
    JobRepository,
    make_snippet,
)
from .services import CategoryService, DocumentService, DuplicateError, NotFoundError, ValidationError


# ---------------------------------------------------------------------------
# In-memory repositories (alternative implementations of the same interfaces)
# ---------------------------------------------------------------------------
class InMemoryDocumentRepository(DocumentRepository):
    def __init__(self):
        self._items: dict[int, Document] = {}
        self._versions: dict[int, list[DocumentVersion]] = {}
        self._stored: dict[int, tuple] = {}
        self._next_id = 1

    def _active(self):
        return [d for d in self._items.values() if d.deleted_at is None]

    def get_by_id(self, document_id, include_trashed=False):
        doc = self._items.get(document_id)
        if doc is None or (doc.deleted_at and not include_trashed):
            return None
        return doc

    def search(self, query="", category_id=None, sort="newest"):
        results = self._active()
        if query:
            q = query.lower()
            results = [d for d in results if q in d.title.lower() or q in d.description.lower()
                       or q in d.original_filename.lower() or q in d.extracted_text.lower()]
        if category_id:
            results = [d for d in results if d.category and d.category.pk == category_id]
        field = SORT_OPTIONS[sort]
        key = field.lstrip("-")
        if key == "uploaded_at":
            key = "pk"  # insertion order stands in for timestamps here
        results = sorted(results, key=lambda d: getattr(d, key), reverse=field.startswith("-"))
        for d in results:
            d.snippet = make_snippet(d.extracted_text, query) if query else ""
        return results

    def find_by_checksum(self, checksum, exclude_id=None):
        return next((d for d in self._items.values() if d.checksum == checksum and d.pk != exclude_id), None)

    def trashed(self):
        return [d for d in self._items.values() if d.deleted_at]

    def trashed_before(self, cutoff):
        return [d for d in self.trashed() if d.deleted_at < cutoff]

    def versions(self, document):
        return sorted(self._versions.get(document.pk, []), key=lambda v: v.number, reverse=True)

    def get_version(self, document, number):
        return next((v for v in self._versions.get(document.pk, []) if v.number == number), None)

    def stats(self):
        active = self._active()
        return {"count": len(active), "total_size": sum(d.file_size for d in active)}

    def trash_stats(self):
        trashed = self.trashed()
        return {"count": len(trashed), "total_size": sum(d.file_size for d in trashed)}

    def recent(self, limit=5):
        return sorted(self._active(), key=lambda d: d.pk, reverse=True)[:limit]

    def count_uploaded_since(self, since):
        return sum(1 for d in self._active() if d.uploaded_at >= since)

    def storage_by_category(self):
        groups: dict[str, dict] = {}
        for d in self._active():
            name = d.category.name if d.category else "Unfiled"
            row = groups.setdefault(name, {"name": name, "document_count": 0, "total_size": 0})
            row["document_count"] += 1
            row["total_size"] += d.file_size
        return sorted(groups.values(), key=lambda r: r["total_size"], reverse=True)

    def add(self, document):
        document.pk = self._next_id
        document.uploaded_at = document.uploaded_at or timezone.now()
        self._next_id += 1
        self._items[document.pk] = document
        self._remember_file(document)
        return document

    def save(self, document):
        self._items[document.pk] = document
        return document

    def save_processing(self, document):
        return self.save(document)

    def _archive(self, document, filename, size, checksum):
        self._versions.setdefault(document.pk, []).append(DocumentVersion(
            number=document.version, original_filename=filename, file_size=size,
            checksum=checksum, created_at=timezone.now(), replaced_at=timezone.now(),
        ))

    def _remember_file(self, document):
        # Like the database row: the stored file's details, unaffected by in-memory edits
        self._stored[document.pk] = (document.original_filename, document.file_size, document.checksum)

    def replace_file(self, document, new_file):
        self._archive(document, *self._stored[document.pk])
        document.file = new_file
        document.version += 1
        self._remember_file(document)
        return self.save(document)

    def restore_version(self, document, version):
        self._archive(document, *self._stored[document.pk])
        document.original_filename, document.file_size = version.original_filename, version.file_size
        document.checksum = version.checksum
        document.version += 1
        self._remember_file(document)
        return self.save(document)

    def attach_thumbnail(self, document, name, content):
        document.thumbnail = name
        return document

    def trash(self, document):
        document.deleted_at = timezone.now()
        return document

    def restore(self, document):
        document.deleted_at = None
        return document

    def purge(self, document):
        self._items.pop(document.pk, None)
        self._versions.pop(document.pk, None)


class InMemoryCategoryRepository(CategoryRepository):
    def __init__(self, names=()):
        self._items: dict[int, Category] = {}
        for name in names:
            self.add(Category(name=name))

    def list_all(self):
        return sorted(self._items.values(), key=lambda c: c.name)

    def get_by_id(self, category_id):
        return self._items.get(category_id)

    def exists_by_name(self, name):
        return any(c.name.lower() == name.lower() for c in self._items.values())

    def add(self, category):
        category.pk = len(self._items) + 1
        self._items[category.pk] = category
        return category

    def delete(self, category):
        self._items.pop(category.pk, None)


class InMemoryActivityRepository(ActivityRepository):
    def __init__(self):
        self.items: list[Activity] = []

    def add(self, activity):
        activity.created_at = timezone.now()
        self.items.insert(0, activity)
        return activity

    def for_document(self, document_id, limit=50):
        return [a for a in self.items if a.document_id == document_id][:limit]

    def recent(self, limit=20):
        return self.items[:limit]


class InMemoryJobRepository(JobRepository):
    def __init__(self):
        self.queued: list[int] = []

    def enqueue(self, document_id):
        if document_id not in self.queued:
            self.queued.append(document_id)
        return Job(document_id=document_id)

    def claim_next(self, worker):
        return Job(document_id=self.queued.pop(0), worker=worker) if self.queued else None

    def complete(self, job):
        pass

    def fail(self, job, error):
        pass

    def counts(self):
        return {"queued": len(self.queued), "running": 0, "done": 0, "failed": 0}

    def requeue_stale(self, older_than):
        return 0


class RecordingBus(EventBus):
    """An event bus that also remembers every event, so tests can assert on them."""

    def __init__(self):
        super().__init__()
        self.published: list[events.Event] = []

    def publish(self, event):
        self.published.append(event)
        super().publish(event)

    def names(self):
        return [e.name for e in self.published]


def make_file(name="report.pdf", content=b"%PDF-1.4 test", content_type="application/pdf"):
    return SimpleUploadedFile(name, content, content_type=content_type)


def make_pdf(text="Quarterly revenue grew by twelve percent") -> bytes:
    """A real one-page PDF with a line of text, built by hand (no extra test dependency)."""
    stream = f"BT /F1 18 Tf 20 100 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 420 200] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return out


def make_docx(*paragraphs: str) -> bytes:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>')
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# 1. Business logic tests: no database
# ---------------------------------------------------------------------------
@override_settings(MAX_UPLOAD_SIZE_MB=1)
class DocumentServiceTests(SimpleTestCase):
    def setUp(self):
        self.categories = InMemoryCategoryRepository(["Reports", "Memos"])
        self.activity = InMemoryActivityRepository()
        self.jobs = InMemoryJobRepository()
        self.bus = RecordingBus()
        self.bus.subscribe(events.ALL_EVENTS, ActivityLogger(self.activity))
        for name in ProcessingScheduler.TRIGGERS:
            self.bus.subscribe(name, ProcessingScheduler(self.jobs))
        self.service = DocumentService(
            documents=InMemoryDocumentRepository(), categories=self.categories, bus=self.bus, activity=self.activity,
        )

    def test_upload_sets_file_metadata_and_checksum(self):
        doc = self.service.upload_document(title="  Q1 Report ", uploaded_file=make_file(), category_id=1)
        self.assertEqual(doc.title, "Q1 Report")
        self.assertEqual(doc.original_filename, "report.pdf")
        self.assertEqual(doc.file_size, len(b"%PDF-1.4 test"))
        self.assertEqual(doc.category.name, "Reports")
        self.assertEqual(len(doc.checksum), 64)
        self.assertEqual(doc.status, Document.Status.QUEUED)

    def test_rejects_disallowed_extension(self):
        with self.assertRaises(ValidationError):
            self.service.upload_document(title="Script", uploaded_file=make_file("virus.exe"))

    def test_rejects_empty_file(self):
        with self.assertRaises(ValidationError):
            self.service.upload_document(title="Empty", uploaded_file=make_file(content=b""))

    def test_rejects_file_over_size_limit(self):
        big = make_file(content=b"x" * (1024 * 1024 + 1))
        with self.assertRaises(ValidationError):
            self.service.upload_document(title="Big", uploaded_file=big)

    def test_rejects_unknown_category(self):
        with self.assertRaises(ValidationError):
            self.service.upload_document(title="X", uploaded_file=make_file(), category_id=99)

    def test_duplicate_file_is_detected_and_can_be_overridden(self):
        first = self.service.upload_document(title="Original", uploaded_file=make_file("a.pdf"))
        with self.assertRaises(DuplicateError) as caught:
            self.service.upload_document(title="Same bytes", uploaded_file=make_file("b.pdf"))
        self.assertEqual(caught.exception.existing.pk, first.pk)
        copy = self.service.upload_document(title="Copy", uploaded_file=make_file("b.pdf"), allow_duplicate=True)
        self.assertNotEqual(copy.pk, first.pk)

    def test_search_and_filter(self):
        self.service.upload_document(title="Budget 2026", uploaded_file=make_file(), category_id=1)
        self.service.upload_document(title="Staff memo", uploaded_file=make_file("memo.txt", b"memo"), category_id=2)
        self.assertEqual([d.title for d in self.service.list_documents(query="budget")], ["Budget 2026"])
        self.assertEqual([d.title for d in self.service.list_documents(category_id=2)], ["Staff memo"])
        self.assertEqual(len(self.service.list_documents(sort="not-a-real-sort")), 2)

    def test_replacing_the_file_keeps_the_old_one_as_a_version(self):
        doc = self.service.upload_document(title="Draft", uploaded_file=make_file())
        self.service.update_document(doc.pk, title="Final", new_file=make_file("final.docx", b"new content"))
        updated = self.service.get_document(doc.pk)
        self.assertEqual((updated.title, updated.original_filename, updated.version), ("Final", "final.docx", 2))
        self.assertEqual([v.original_filename for v in self.service.versions(updated)], ["report.pdf"])

        restored = self.service.restore_version(doc.pk, 1)
        self.assertEqual((restored.original_filename, restored.version), ("report.pdf", 3))
        self.assertEqual([v.number for v in self.service.versions(restored)], [2, 1])

    def test_same_file_again_is_not_a_new_version(self):
        doc = self.service.upload_document(title="Draft", uploaded_file=make_file())
        self.service.update_document(doc.pk, title="Draft", new_file=make_file())
        self.assertEqual(self.service.get_document(doc.pk).version, 1)

    def test_trash_restore_and_purge(self):
        doc = self.service.upload_document(title="Old memo", uploaded_file=make_file())
        self.service.delete_document(doc.pk)
        with self.assertRaises(NotFoundError):
            self.service.get_document(doc.pk)  # gone from the archive...
        self.assertEqual([d.pk for d in self.service.trash()], [doc.pk])  # ...but kept in the trash
        self.assertEqual(self.service.summary()["trash"], 1)

        self.service.restore_document(doc.pk)
        self.assertEqual(self.service.get_document(doc.pk).title, "Old memo")

        with self.assertRaises(ValidationError):
            self.service.purge_document(doc.pk)  # must be in the trash first
        self.service.delete_document(doc.pk)
        self.service.purge_document(doc.pk)
        with self.assertRaises(NotFoundError):
            self.service.get_document(doc.pk, include_trashed=True)

    def test_expired_trash_is_purged(self):
        old = self.service.upload_document(title="Old", uploaded_file=make_file(content=b"old"))
        new = self.service.upload_document(title="New", uploaded_file=make_file(content=b"new"))
        self.service.delete_document(old.pk)
        self.service.delete_document(new.pk)
        old.deleted_at = timezone.now() - timedelta(days=31)
        self.assertEqual(self.service.purge_expired(), 1)
        self.assertEqual([d.pk for d in self.service.trash()], [new.pk])

    # --- Observer pattern ------------------------------------------------------
    def test_service_publishes_events_and_observers_react(self):
        doc = self.service.upload_document(title="Plan", uploaded_file=make_file())
        self.service.update_document(doc.pk, title="Plan v2", new_file=make_file("plan.pdf", b"%PDF v2"))
        self.service.delete_document(doc.pk)
        self.service.restore_document(doc.pk)

        self.assertEqual(self.bus.names(), [events.DOCUMENT_FILED, events.FILE_REPLACED, events.DOCUMENT_UPDATED,
                                            events.DOCUMENT_TRASHED, events.DOCUMENT_RESTORED])
        # ActivityLogger wrote one line per event, newest first
        self.assertEqual([a.event for a in self.service.activity_for(doc)][0], events.DOCUMENT_RESTORED)
        self.assertEqual(len(self.activity.items), 5)
        # ProcessingScheduler queued work only when a file arrived (filed, replaced)
        self.assertEqual(self.jobs.queued, [doc.pk])

    def test_a_new_observer_needs_no_service_change(self):
        seen = []
        self.bus.subscribe(events.DOCUMENT_TRASHED, lambda event: seen.append(event.document_ref))
        doc = self.service.upload_document(title="Plan", uploaded_file=make_file())
        self.service.delete_document(doc.pk)
        self.assertEqual(seen, [doc.ref])

    # --- Overview --------------------------------------------------------------
    def test_dashboard_stats(self):
        self.service.upload_document(title="A", uploaded_file=make_file(content=b"12345"))
        self.assertEqual(self.service.dashboard_stats(), {"count": 1, "total_size": 5, "categories": 2})

    def test_dashboard_summary(self):
        self.service.upload_document(title="Old", uploaded_file=make_file(content=b"x" * 30), category_id=1)
        self.service.upload_document(title="New", uploaded_file=make_file(content=b"y" * 10), category_id=2)
        self.service.documents.get_by_id(1).uploaded_at = timezone.now() - timedelta(days=30)

        summary = self.service.dashboard()
        self.assertEqual(summary["this_week"], 1)
        self.assertEqual([d.title for d in summary["recent"]], ["New", "Old"])
        self.assertEqual([(r["name"], r["percent"]) for r in summary["breakdown"]], [("Reports", 75.0), ("Memos", 25.0)])
        self.assertEqual(len(summary["activity"]), 2)

    def test_dashboard_with_no_documents(self):
        summary = self.service.dashboard()
        self.assertEqual((summary["count"], summary["breakdown"], summary["recent"]), (0, [], []))


class ExtractionTests(SimpleTestCase):
    def test_pdf_text_pages_and_thumbnail(self):
        result = extract(make_pdf("Quarterly revenue grew"), ".pdf")
        self.assertIn("Quarterly revenue grew", result.text)
        self.assertEqual(result.pages, 1)
        self.assertTrue(result.thumbnail.startswith(b"\x89PNG"))

    def test_docx_text(self):
        result = extract(make_docx("Vendor agrees to deliver", "Payment within 30 days"), ".docx")
        self.assertEqual(result.text, "Vendor agrees to deliver\nPayment within 30 days")

    def test_plain_text_and_unknown_types(self):
        self.assertEqual(extract("café notes\nline two".encode(), ".txt").text, "café notes\nline two")
        self.assertEqual(extract(b"PK\x03\x04", ".zip").text, "")

    def test_snippet_escapes_html_and_marks_matches(self):
        snippet = make_snippet("Intro <script>x</script> the budget for 2027 is final", "budget")
        self.assertIn("<mark>budget</mark>", snippet)
        self.assertNotIn("<script>", snippet)


class CategoryServiceTests(SimpleTestCase):
    def test_duplicate_names_are_rejected_case_insensitively(self):
        service = CategoryService(categories=InMemoryCategoryRepository(["Reports"]))
        with self.assertRaises(ValidationError):
            service.create_category("reports")

    def test_ensure_defaults_is_idempotent(self):
        service = CategoryService(categories=InMemoryCategoryRepository())
        self.assertEqual(service.ensure_defaults(["A", "B"]), 2)
        self.assertEqual(service.ensure_defaults(["A", "B"]), 0)


# ---------------------------------------------------------------------------
# 2. Integration tests: real database, file storage, observers and worker
# ---------------------------------------------------------------------------
class IntegrationTestCase(TestCase):
    def setUp(self):
        self.media_dir = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.media_dir)
        self.override.enable()
        self.category = Category.objects.create(name="Reports")

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media_dir, ignore_errors=True)

    def upload(self, title="Annual Report", file=None, **extra):
        return self.client.post(reverse("document_upload"), {"title": title, "file": file or make_file("annual.pdf"), **extra})

    def run_worker(self):
        processor = DocumentProcessor(name="test-worker")
        while processor.run_once():
            pass


class DocumentViewTests(IntegrationTestCase):
    def test_full_document_lifecycle(self):
        # Create
        response = self.upload(description="Year-end summary", category=self.category.pk)
        doc = Document.objects.get()
        self.assertRedirects(response, reverse("document_detail", args=[doc.pk]))

        # Read (list, search, detail, download)
        self.assertContains(self.client.get(reverse("document_list")), "Annual Report")
        self.assertContains(self.client.get(reverse("document_list"), {"q": "year-end"}), "Annual Report")
        self.assertNotContains(self.client.get(reverse("document_list"), {"q": "nothing"}), "Annual Report")
        download = self.client.get(reverse("document_download", args=[doc.pk]))
        self.assertEqual(b"".join(download.streaming_content), b"%PDF-1.4 test")
        self.assertIn("attachment", download["Content-Disposition"])

        # Update
        self.client.post(reverse("document_edit", args=[doc.pk]), {"title": "Annual Report v2", "category": ""})
        doc.refresh_from_db()
        self.assertEqual(doc.title, "Annual Report v2")
        self.assertIsNone(doc.category)

        # Delete = move to the trash (row and file kept)
        storage, name = doc.file.storage, doc.file.name
        self.client.post(reverse("document_delete", args=[doc.pk]))
        doc.refresh_from_db()
        self.assertIsNotNone(doc.deleted_at)
        self.assertTrue(storage.exists(name))
        row = 'data-title="Annual Report v2"'  # a row in the record list (the title also appears in the activity feed)
        self.assertNotContains(self.client.get(reverse("records")), row)
        self.assertContains(self.client.get(reverse("trash")), "Annual Report v2")

        # Restore, trash again, then remove for good (row and physical file)
        self.client.post(reverse("document_restore", args=[doc.pk]))
        self.assertContains(self.client.get(reverse("records")), row)
        self.client.post(reverse("document_delete", args=[doc.pk]))
        self.client.post(reverse("document_purge", args=[doc.pk]))
        self.assertFalse(Document.objects.exists())
        self.assertFalse(storage.exists(name))

        # Every step was logged by the ActivityLogger observer; the log outlives the record
        logged = list(Activity.objects.order_by("id").values_list("event", flat=True))
        self.assertEqual(logged, [events.DOCUMENT_FILED, events.DOCUMENT_UPDATED, events.DOCUMENT_TRASHED,
                                  events.DOCUMENT_RESTORED, events.DOCUMENT_TRASHED, events.DOCUMENT_PURGED])
        self.assertContains(self.client.get(reverse("activity")), "Annual Report v2")

    def test_invalid_upload_shows_error(self):
        response = self.upload(title="Bad", file=make_file("bad.exe"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "is not allowed")
        self.assertFalse(Document.objects.exists())

    def test_duplicate_upload_is_flagged(self):
        self.upload(title="First")
        page = self.upload(title="Second")
        self.assertContains(page, "Already on file")
        self.assertEqual(Document.objects.count(), 1)

        ajax = self.client.post(reverse("document_upload"), {"title": "Third", "file": make_file("annual.pdf")},
                                HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(ajax.status_code, 409)
        self.assertEqual(ajax.json()["duplicate"]["ref"], Document.objects.get().ref)

        self.upload(title="Second copy", allow_duplicate="on")
        self.assertEqual(Document.objects.count(), 2)

    def test_version_history_download_and_restore(self):
        self.upload(title="Contract", file=make_file("contract.txt", b"first draft", "text/plain"))
        doc = Document.objects.get()
        self.client.post(reverse("document_edit", args=[doc.pk]), {
            "title": "Contract", "file": make_file("contract.txt", b"signed copy", "text/plain")})
        doc.refresh_from_db()
        self.assertEqual(doc.version, 2)

        old = self.client.get(reverse("version_download", args=[doc.pk, 1]))
        self.assertEqual(b"".join(old.streaming_content), b"first draft")

        self.client.post(reverse("version_restore", args=[doc.pk, 1]))
        doc.refresh_from_db()
        self.assertEqual(doc.version, 3)
        with doc.file.open("rb") as handle:
            self.assertEqual(handle.read(), b"first draft")
        self.assertEqual(sorted(doc.versions.values_list("number", flat=True)), [1, 2])

        # Purging removes every version's file too
        names = [doc.file.name] + [v.file.name for v in doc.versions.all()]
        self.client.post(reverse("document_delete", args=[doc.pk]))
        self.client.post(reverse("document_purge", args=[doc.pk]))
        self.assertFalse(any(doc.file.storage.exists(n) for n in names))

    def test_records_page_shows_overview(self):
        Document.objects.create(title="Budget", file="documents/b.pdf", original_filename="b.pdf",
                                file_size=2048, category=self.category)
        response = self.client.get(reverse("records"))
        self.assertContains(response, "By folder")
        self.assertContains(response, "Budget")
        self.assertContains(response, "--w:100.0%")

    def test_selected_record_opens_in_pane(self):
        doc = Document.objects.create(title="Budget", file="documents/b.pdf", original_filename="b.pdf",
                                      file_size=2048, category=self.category)
        page = self.client.get(reverse("document_detail", args=[doc.pk]))
        self.assertContains(page, f'data-pane-id="{doc.pk}"')
        self.assertContains(page, doc.ref)
        self.assertNotContains(page, "By folder")  # overview is replaced by the record

        pane = self.client.get(reverse("document_pane", args=[doc.pk]))
        self.assertContains(pane, "Budget")
        self.assertContains(pane, 'data-tab="history"')
        self.assertNotContains(pane, "<html")  # only the fragment

    def test_ajax_upload_returns_json(self):
        ok = self.client.post(reverse("document_upload"), {"title": "Via XHR", "file": make_file("x.pdf")},
                              HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        doc = Document.objects.get(title="Via XHR")
        self.assertEqual(ok.json(), {"ok": True, "id": doc.pk, "redirect": reverse("document_detail", args=[doc.pk])})

        bad = self.client.post(reverse("document_upload"), {"title": "", "file": make_file("x.exe")},
                               HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(bad.status_code, 400)
        self.assertIn("title", bad.json()["errors"])

    def test_preview_can_be_framed_by_same_origin(self):
        self.upload(title="Pic", file=make_file("pic.png", b"\x89PNG", "image/png"))
        doc = Document.objects.get()
        response = self.client.get(reverse("document_preview", args=[doc.pk]))
        self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")
        self.assertIn("inline", response["Content-Disposition"])

    def test_missing_document_returns_404(self):
        self.assertEqual(self.client.get(reverse("document_detail", args=[999])).status_code, 404)

    def test_health_endpoint_reports_database_and_queue(self):
        data = self.client.get(reverse("health")).json()
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["database"]["connected"])
        self.assertEqual(data["queue"]["workers"], [])


class WorkerTests(IntegrationTestCase):
    def test_upload_queues_a_job_and_the_worker_processes_it(self):
        self.upload(title="Revenue", file=make_file("revenue.pdf", make_pdf("Quarterly revenue grew")))
        doc = Document.objects.get()
        self.assertEqual(doc.status, Document.Status.QUEUED)
        self.assertEqual(Job.objects.filter(document=doc, state=Job.State.QUEUED).count(), 1)

        self.run_worker()
        doc.refresh_from_db()
        self.assertEqual(doc.status, Document.Status.READY)
        self.assertIn("Quarterly revenue grew", doc.extracted_text)
        self.assertEqual(doc.page_count, 1)
        self.assertTrue(doc.thumbnail)
        self.assertEqual(Job.objects.get().state, Job.State.DONE)
        self.assertEqual(Job.objects.get().worker, "test-worker")
        self.assertTrue(Activity.objects.filter(event=events.PROCESSING_DONE, actor="test-worker").exists())

        thumb = self.client.get(reverse("document_thumbnail", args=[doc.pk]))
        self.assertEqual(thumb["Content-Type"], "image/png")

    def test_search_finds_text_inside_files(self):
        self.upload(title="Vendor contract", file=make_file("v.docx", make_docx("Penalty clause for late delivery")))
        self.run_worker()
        page = self.client.get(reverse("records"), {"q": "penalty"})
        self.assertContains(page, "Vendor contract")
        self.assertContains(page, "<mark>")

    def test_unreadable_file_is_marked_failed_not_crashed(self):
        self.upload(title="Broken", file=make_file("broken.pdf", b"%PDF-1.4 not really a pdf"))
        self.run_worker()
        doc = Document.objects.get()
        self.assertEqual(doc.status, Document.Status.FAILED)
        self.assertEqual(Job.objects.get().state, Job.State.FAILED)
        self.assertContains(self.client.get(reverse("document_pane", args=[doc.pk])), "Unreadable")
