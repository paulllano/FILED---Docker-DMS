"""
Service layer (business logic).

Services enforce the application's rules (allowed file types, size limit,
duplicate detection, the trash, version history, ...) and delegate every data
operation to a repository. They never import the ORM query API directly,
which is what keeps business logic independent of the database.

After each change a service *publishes an event* (Observer pattern, see
events.py). It doesn't know or care what reacts: the activity log, the
worker queue, or anything added later.
"""
import hashlib
import mimetypes
import os
from datetime import timedelta

from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.utils import timezone

from . import events
from .events import Event, EventBus, get_event_bus
from .models import Category, Document, DocumentVersion
from .repositories import (
    SORT_OPTIONS,
    ActivityRepository,
    CategoryRepository,
    DjangoActivityRepository,
    DjangoCategoryRepository,
    DjangoJobRepository,
    DjangoWorkerRepository,
    DocumentRepository,
    JobRepository,
    WorkerRepository,
    document_repository,
)

ALLOWED_EXTENSIONS = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".txt", ".csv", ".png", ".jpg", ".jpeg", ".gif", ".zip",
}
TRASH_RETENTION_DAYS = 30
WORKER_TIMEOUT_SECONDS = 15


class ServiceError(Exception):
    """Base class for errors the UI should show to the user."""


class NotFoundError(ServiceError):
    pass


class ValidationError(ServiceError):
    pass


class DuplicateError(ServiceError):
    """The exact same file (same SHA-256) is already on file."""

    def __init__(self, existing: Document):
        self.existing = existing
        where = "in the trash" if existing.is_trashed else "on file"
        super().__init__(f"This exact file is already {where} as {existing.ref} “{existing.title}”.")


def file_checksum(uploaded_file) -> str:
    """SHA-256 of the file's bytes, read in chunks so large files don't fill memory."""
    digest = hashlib.sha256()
    for chunk in uploaded_file.chunks():
        digest.update(chunk)
    uploaded_file.seek(0)
    return digest.hexdigest()


class DocumentService:
    def __init__(
        self,
        documents: DocumentRepository | None = None,
        categories: CategoryRepository | None = None,
        bus: EventBus | None = None,
        activity: ActivityRepository | None = None,
    ):
        # Dependency injection: production uses the Django repositories and the
        # real event bus; tests pass in-memory repositories and their own bus.
        self.documents = documents or document_repository()
        self.categories = categories or DjangoCategoryRepository()
        self.bus = bus or get_event_bus()
        self.activity = activity or DjangoActivityRepository()

    # --- Queries -------------------------------------------------------------
    def list_documents(self, query: str = "", category_id: int | None = None, sort: str = "newest") -> list[Document]:
        if sort not in SORT_OPTIONS:
            sort = "newest"
        return self.documents.search(query=query.strip(), category_id=category_id, sort=sort)

    def get_document(self, document_id: int, include_trashed: bool = False) -> Document:
        document = self.documents.get_by_id(document_id, include_trashed=include_trashed)
        if document is None:
            raise NotFoundError(f"Record FL-{document_id:04d} does not exist.")
        return document

    def versions(self, document: Document) -> list[DocumentVersion]:
        return self.documents.versions(document)

    def get_version(self, document: Document, number: int) -> DocumentVersion:
        version = self.documents.get_version(document, number)
        if version is None:
            raise NotFoundError(f"{document.ref} has no version {number}.")
        return version

    def activity_for(self, document: Document, limit: int = 50):
        return self.activity.for_document(document.pk, limit)

    def recent_activity(self, limit: int = 20):
        return self.activity.recent(limit)

    def trash(self) -> list[Document]:
        return self.documents.trashed()

    def dashboard_stats(self) -> dict:
        stats = self.documents.stats()
        stats["categories"] = len(self.categories.list_all())
        return stats

    def summary(self) -> dict:
        """Small figures for the sidebar: record count, bytes on file, filed this week, trash."""
        stats = self.documents.stats()
        stats["this_week"] = self.documents.count_uploaded_since(timezone.now() - timedelta(days=7))
        stats["trash"] = self.documents.trash_stats()["count"]
        return stats

    def dashboard(self, recent_limit: int = 6) -> dict:
        """Everything the overview pane needs, assembled from repository queries."""
        summary = self.dashboard_stats()
        total = summary["total_size"]
        breakdown = self.documents.storage_by_category()
        for row in breakdown:
            row["percent"] = round(row["total_size"] * 100 / total, 1) if total else 0.0
        summary.update(
            this_week=self.documents.count_uploaded_since(timezone.now() - timedelta(days=7)),
            recent=self.documents.recent(recent_limit),
            breakdown=breakdown,
            activity=self.activity.recent(6),
        )
        return summary

    # --- Commands ------------------------------------------------------------
    def upload_document(
        self,
        *,
        title: str,
        uploaded_file: UploadedFile,
        description: str = "",
        category_id: int | None = None,
        allow_duplicate: bool = False,
    ) -> Document:
        self._validate_file(uploaded_file)
        checksum = file_checksum(uploaded_file)
        existing = self.documents.find_by_checksum(checksum)
        if existing and not allow_duplicate:
            raise DuplicateError(existing)

        document = Document(
            title=title.strip(),
            description=description.strip(),
            category=self._resolve_category(category_id),
            file=uploaded_file,
            checksum=checksum,
            status=Document.Status.QUEUED,
        )
        self._apply_file_metadata(document, uploaded_file)
        self.documents.add(document)
        note = f" (a copy of {existing.ref})" if existing else ""
        self._publish(events.DOCUMENT_FILED, document, f"Filed {document.original_filename}{note}",
                      folder=document.category.name if document.category else "")
        return document

    def update_document(
        self,
        document_id: int,
        *,
        title: str,
        description: str = "",
        category_id: int | None = None,
        new_file: UploadedFile | None = None,
    ) -> Document:
        document = self.get_document(document_id)
        changes = self._describe_changes(document, title.strip(), description.strip(), category_id)
        document.title = title.strip()
        document.description = description.strip()
        document.category = self._resolve_category(category_id)

        if new_file:
            self._validate_file(new_file)
            checksum = file_checksum(new_file)
            if checksum != document.checksum:  # re-uploading the same bytes is not a new version
                old_version = document.version
                self._apply_file_metadata(document, new_file)
                document.checksum = checksum
                self._reset_processing(document)
                self.documents.replace_file(document, new_file)
                self._publish(events.FILE_REPLACED, document,
                              f"Replaced the file with {document.original_filename} (v{old_version} kept)")
                if changes:
                    self._publish(events.DOCUMENT_UPDATED, document, "Changed " + ", ".join(changes))
                return document

        self.documents.save(document)
        if changes:
            self._publish(events.DOCUMENT_UPDATED, document, "Changed " + ", ".join(changes))
        return document

    def restore_version(self, document_id: int, number: int) -> Document:
        document = self.get_document(document_id)
        version = self.get_version(document, number)
        self._reset_processing(document)
        self.documents.restore_version(document, version)
        self._publish(events.VERSION_RESTORED, document,
                      f"Restored v{number} ({version.original_filename}) as v{document.version}")
        return document

    def delete_document(self, document_id: int) -> Document:
        """Move a record to the trash. The file is kept until the trash is emptied."""
        document = self.get_document(document_id)
        self.documents.trash(document)
        self._publish(events.DOCUMENT_TRASHED, document, "Moved to the trash")
        return document

    def restore_document(self, document_id: int) -> Document:
        document = self.get_document(document_id, include_trashed=True)
        if not document.is_trashed:
            return document
        self.documents.restore(document)
        self._publish(events.DOCUMENT_RESTORED, document, "Restored from the trash")
        return document

    def purge_document(self, document_id: int, actor: str = "web", reason: str = "Removed for good") -> Document:
        document = self.get_document(document_id, include_trashed=True)
        if not document.is_trashed:
            raise ValidationError(f"{document.ref} is not in the trash. Move it to the trash first.")
        self._publish(events.DOCUMENT_PURGED, document, reason, actor=actor)
        self.documents.purge(document)
        return document

    def empty_trash(self) -> int:
        trashed = self.documents.trashed()
        for document in trashed:
            self._publish(events.DOCUMENT_PURGED, document, "Removed for good (trash emptied)")
            self.documents.purge(document)
        return len(trashed)

    def purge_expired(self, actor: str = "worker", days: int = TRASH_RETENTION_DAYS) -> int:
        """Housekeeping run by the worker: records in the trash longer than `days` are removed."""
        expired = self.documents.trashed_before(timezone.now() - timedelta(days=days))
        for document in expired:
            self._publish(events.DOCUMENT_PURGED, document, f"Removed after {days} days in the trash", actor=actor)
            self.documents.purge(document)
        return len(expired)

    # --- Business rules ------------------------------------------------------
    @property
    def max_upload_bytes(self) -> int:
        return settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    def _validate_file(self, uploaded_file: UploadedFile) -> None:
        extension = os.path.splitext(uploaded_file.name)[1].lower()
        if extension not in ALLOWED_EXTENSIONS:
            allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
            raise ValidationError(f"File type '{extension or 'none'}' is not allowed. Allowed types: {allowed}.")
        if uploaded_file.size == 0:
            raise ValidationError("The uploaded file is empty.")
        if uploaded_file.size > self.max_upload_bytes:
            raise ValidationError(f"File is too large. The maximum size is {settings.MAX_UPLOAD_SIZE_MB} MB.")

    def _resolve_category(self, category_id: int | None) -> Category | None:
        if not category_id:
            return None
        category = self.categories.get_by_id(int(category_id))
        if category is None:
            raise ValidationError("The selected folder does not exist.")
        return category

    def _describe_changes(self, document: Document, title: str, description: str, category_id) -> list[str]:
        changes = []
        if title != document.title:
            changes.append(f"title to “{title}”")
        if description != document.description:
            changes.append("description")
        if (category_id or None) != document.category_id:
            new = self.categories.get_by_id(int(category_id)) if category_id else None
            changes.append(f"folder to {new.name if new else 'Unfiled'}")
        return changes

    @staticmethod
    def _reset_processing(document: Document) -> None:
        """A new file must be read again by the worker."""
        document.status = Document.Status.QUEUED
        document.extracted_text = ""
        document.page_count = None
        document.processed_at = None
        document.processing_error = ""

    @staticmethod
    def _apply_file_metadata(document: Document, uploaded_file: UploadedFile) -> None:
        name = os.path.basename(uploaded_file.name)
        document.original_filename = name
        document.file_size = uploaded_file.size
        document.content_type = (
            getattr(uploaded_file, "content_type", None)
            or mimetypes.guess_type(name)[0]
            or "application/octet-stream"
        )

    def _publish(self, name: str, document: Document, summary: str, actor: str = "web", **data) -> None:
        self.bus.publish(Event.for_document(name, document, summary, actor=actor, **data))


class CategoryService:
    def __init__(self, categories: CategoryRepository | None = None):
        self.categories = categories or DjangoCategoryRepository()

    def list_categories(self) -> list[Category]:
        return self.categories.list_all()

    def create_category(self, name: str, description: str = "") -> Category:
        name = name.strip()
        if not name:
            raise ValidationError("Folder name is required.")
        if self.categories.exists_by_name(name):
            raise ValidationError(f"A folder named '{name}' already exists.")
        return self.categories.add(Category(name=name, description=description.strip()))

    def delete_category(self, category_id: int) -> str:
        category = self.categories.get_by_id(category_id)
        if category is None:
            raise NotFoundError(f"Folder #{category_id} does not exist.")
        name = category.name
        self.categories.delete(category)
        return name

    def ensure_defaults(self, names: list[str]) -> int:
        """Create starter categories that don't exist yet; returns how many were created."""
        created = 0
        for name in names:
            if not self.categories.exists_by_name(name):
                self.categories.add(Category(name=name))
                created += 1
        return created


class QueueService:
    """What the worker containers are doing, for the sidebar and /health/."""

    def __init__(self, jobs: JobRepository | None = None, workers: WorkerRepository | None = None):
        self.jobs = jobs or DjangoJobRepository()
        self.workers = workers or DjangoWorkerRepository()

    def status(self) -> dict:
        counts = self.jobs.counts()
        alive = self.workers.alive(timezone.now() - timedelta(seconds=WORKER_TIMEOUT_SECONDS))
        return {
            "workers": [w.name for w in alive],
            "queued": counts["queued"],
            "running": counts["running"],
            "done": counts["done"],
            "failed": counts["failed"],
        }
