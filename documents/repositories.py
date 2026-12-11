"""
REPOSITORY PATTERN
==================

A repository sits between the business logic (services.py) and the data
source (PostgreSQL via the Django ORM, plus the file storage on the
`media_data` volume).

* `DocumentRepository`, `CategoryRepository`, `ActivityRepository`,
  `JobRepository` and `WorkerRepository` are ABSTRACT INTERFACES: they state
  *what* data operations exist, not *how* they are done.
* The `Django...Repository` classes are the CONCRETE implementations that use
  the Django ORM and file storage.
* `PostgresDocumentRepository` is a second implementation of the same
  interface that swaps simple text matching for PostgreSQL full-text search.
  `document_repository()` picks it when the database is PostgreSQL.

Because services depend only on the interfaces, the data layer can be swapped
(PostgreSQL search, SQLite fallback, the in-memory repositories in tests.py)
without touching any business logic or view code. Every ORM query in this
project lives in this file.
"""
import re
from abc import ABC, abstractmethod
from datetime import datetime

from django.core.files import File
from django.core.files.base import ContentFile
from django.db import connection, transaction
from django.db.models import Count, F, Q, Sum
from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import SafeString, mark_safe

from .models import Activity, Category, Document, DocumentVersion, Job, WorkerHeartbeat

# Public sort keys -> ORM ordering. Kept here because ordering is a data-access concern.
SORT_OPTIONS = {
    "relevance": "-uploaded_at",  # PostgreSQL ranks matches; other back ends fall back to newest
    "newest": "-uploaded_at",
    "oldest": "uploaded_at",
    "title": "title",
    "size": "-file_size",
}


def make_snippet(text: str, query: str, radius: int = 70) -> SafeString | str:
    """A short, HTML-escaped excerpt around the first match, with matches wrapped in <mark>."""
    terms = [t for t in re.split(r"\s+", query.strip()) if len(t) > 1]
    if not text or not terms:
        return ""
    lower = text.lower()
    positions = [p for p in (lower.find(t.lower()) for t in terms) if p >= 0]
    if not positions:
        return ""
    start = max(0, min(positions) - radius)
    end = min(len(text), min(positions) + radius)
    html = escape(" ".join(text[start:end].split()))
    pattern = "|".join(re.escape(escape(t)) for t in sorted(set(terms), key=len, reverse=True))
    html = re.sub(f"({pattern})", r"<mark>\1</mark>", html, flags=re.IGNORECASE)
    return mark_safe(("… " if start else "") + html + (" …" if end < len(text) else ""))


# ---------------------------------------------------------------------------
# Interfaces (abstractions)
# ---------------------------------------------------------------------------
class DocumentRepository(ABC):
    """Contract for any component that can store and retrieve documents."""

    # Reads
    @abstractmethod
    def get_by_id(self, document_id: int, include_trashed: bool = False) -> Document | None: ...

    @abstractmethod
    def search(self, query: str = "", category_id: int | None = None, sort: str = "newest") -> list[Document]:
        """Records not in the trash. With a query, each result may carry a `snippet` (safe HTML)."""

    @abstractmethod
    def find_by_checksum(self, checksum: str, exclude_id: int | None = None) -> Document | None: ...

    @abstractmethod
    def trashed(self) -> list[Document]: ...

    @abstractmethod
    def trashed_before(self, cutoff: datetime) -> list[Document]: ...

    @abstractmethod
    def versions(self, document: Document) -> list[DocumentVersion]: ...

    @abstractmethod
    def get_version(self, document: Document, number: int) -> DocumentVersion | None: ...

    @abstractmethod
    def stats(self) -> dict: ...

    @abstractmethod
    def trash_stats(self) -> dict: ...

    @abstractmethod
    def recent(self, limit: int = 5) -> list[Document]: ...

    @abstractmethod
    def count_uploaded_since(self, since: datetime) -> int: ...

    @abstractmethod
    def storage_by_category(self) -> list[dict]:
        """Rows of {"name", "document_count", "total_size"}, largest first."""

    # Writes
    @abstractmethod
    def add(self, document: Document) -> Document: ...

    @abstractmethod
    def save(self, document: Document) -> Document: ...

    @abstractmethod
    def save_processing(self, document: Document) -> Document:
        """Save only what the worker produces, so it never overwrites a user's edit."""

    @abstractmethod
    def replace_file(self, document: Document, new_file: File) -> Document:
        """Keep the current file as a DocumentVersion, then store the new one."""

    @abstractmethod
    def restore_version(self, document: Document, version: DocumentVersion) -> Document:
        """Keep the current file as a version, then copy the old version back as the current file."""

    @abstractmethod
    def attach_thumbnail(self, document: Document, name: str, content: bytes) -> Document: ...

    @abstractmethod
    def trash(self, document: Document) -> Document: ...

    @abstractmethod
    def restore(self, document: Document) -> Document: ...

    @abstractmethod
    def purge(self, document: Document) -> None:
        """Delete the row, every version and every stored file. Cannot be undone."""


class CategoryRepository(ABC):
    """Contract for any component that can store and retrieve categories."""

    @abstractmethod
    def list_all(self) -> list[Category]: ...

    @abstractmethod
    def get_by_id(self, category_id: int) -> Category | None: ...

    @abstractmethod
    def exists_by_name(self, name: str) -> bool: ...

    @abstractmethod
    def add(self, category: Category) -> Category: ...

    @abstractmethod
    def delete(self, category: Category) -> None: ...


class ActivityRepository(ABC):
    @abstractmethod
    def add(self, activity: Activity) -> Activity: ...

    @abstractmethod
    def for_document(self, document_id: int, limit: int = 50) -> list[Activity]: ...

    @abstractmethod
    def recent(self, limit: int = 20) -> list[Activity]: ...


class JobRepository(ABC):
    @abstractmethod
    def enqueue(self, document_id: int) -> Job: ...

    @abstractmethod
    def claim_next(self, worker: str) -> Job | None:
        """Take the oldest queued job. Safe when several worker containers run at once."""

    @abstractmethod
    def complete(self, job: Job) -> None: ...

    @abstractmethod
    def fail(self, job: Job, error: str) -> None: ...

    @abstractmethod
    def counts(self) -> dict: ...

    @abstractmethod
    def requeue_stale(self, older_than: datetime) -> int:
        """Put back jobs left 'running' by a worker that was stopped mid-job."""


class WorkerRepository(ABC):
    @abstractmethod
    def beat(self, name: str, started_at: datetime, jobs_done: int) -> None: ...

    @abstractmethod
    def alive(self, since: datetime) -> list[WorkerHeartbeat]: ...

    @abstractmethod
    def remove(self, name: str) -> None: ...


# ---------------------------------------------------------------------------
# Concrete implementations (Django ORM + database + file storage)
# ---------------------------------------------------------------------------
class DjangoDocumentRepository(DocumentRepository):
    def _all(self):
        return Document.objects.select_related("category")

    def _active(self):
        return self._all().filter(deleted_at__isnull=True)

    # --- reads -----------------------------------------------------------------
    def get_by_id(self, document_id: int, include_trashed: bool = False) -> Document | None:
        qs = self._all() if include_trashed else self._active()
        return qs.filter(pk=document_id).first()

    def _text_filter(self, query: str) -> Q:
        return (
            Q(title__icontains=query)
            | Q(description__icontains=query)
            | Q(original_filename__icontains=query)
            | Q(category__name__icontains=query)
            | Q(extracted_text__icontains=query)
        )

    def search(self, query: str = "", category_id: int | None = None, sort: str = "newest") -> list[Document]:
        qs = self._active()
        if category_id:
            qs = qs.filter(category_id=category_id)
        if query:
            qs = qs.filter(self._text_filter(query))
        results = list(qs.order_by(SORT_OPTIONS.get(sort, SORT_OPTIONS["newest"]), "-id"))
        for doc in results:
            doc.snippet = make_snippet(doc.extracted_text, query) if query else ""
        return results

    def find_by_checksum(self, checksum: str, exclude_id: int | None = None) -> Document | None:
        if not checksum:
            return None
        qs = self._all().filter(checksum=checksum)
        if exclude_id:
            qs = qs.exclude(pk=exclude_id)
        return qs.order_by("deleted_at", "uploaded_at").first()  # prefer an active record

    def trashed(self) -> list[Document]:
        return list(self._all().filter(deleted_at__isnull=False).order_by("-deleted_at"))

    def trashed_before(self, cutoff: datetime) -> list[Document]:
        return list(self._all().filter(deleted_at__lt=cutoff))

    def versions(self, document: Document) -> list[DocumentVersion]:
        return list(document.versions.order_by("-number"))

    def get_version(self, document: Document, number: int) -> DocumentVersion | None:
        return document.versions.filter(number=number).first()

    def stats(self) -> dict:
        totals = Document.objects.filter(deleted_at__isnull=True).aggregate(count=Count("id"), total_size=Sum("file_size"))
        return {"count": totals["count"] or 0, "total_size": totals["total_size"] or 0}

    def trash_stats(self) -> dict:
        totals = Document.objects.filter(deleted_at__isnull=False).aggregate(count=Count("id"), total_size=Sum("file_size"))
        return {"count": totals["count"] or 0, "total_size": totals["total_size"] or 0}

    def recent(self, limit: int = 5) -> list[Document]:
        return list(self._active().order_by("-uploaded_at")[:limit])

    def count_uploaded_since(self, since: datetime) -> int:
        return Document.objects.filter(deleted_at__isnull=True, uploaded_at__gte=since).count()

    def storage_by_category(self) -> list[dict]:
        rows = (
            Document.objects.filter(deleted_at__isnull=True)
            .values("category__name")
            .annotate(document_count=Count("id"), total_size=Sum("file_size"))
            .order_by("-total_size")
        )
        return [
            {
                "name": row["category__name"] or "Unfiled",
                "document_count": row["document_count"],
                "total_size": row["total_size"] or 0,
            }
            for row in rows
        ]

    # --- writes ----------------------------------------------------------------
    def add(self, document: Document) -> Document:
        document.save()  # writes the row to PostgreSQL and the file to /app/media
        return document

    def save(self, document: Document) -> Document:
        document.save()
        return document

    PROCESSING_FIELDS = ["status", "extracted_text", "page_count", "processed_at", "processing_error", "checksum"]

    def save_processing(self, document: Document) -> Document:
        document.save(update_fields=self.PROCESSING_FIELDS)
        return document

    def _archive_current_file(self, document: Document) -> None:
        previous = document.versions.order_by("-number").first()
        DocumentVersion.objects.create(
            document=document,
            number=document.version,
            file=document.file.name,  # the old file stays on disk, now owned by the version
            original_filename=document.original_filename,
            file_size=document.file_size,
            content_type=document.content_type,
            checksum=document.checksum,
            created_at=previous.replaced_at if previous else document.uploaded_at,
        )

    def _drop_thumbnail(self, document: Document) -> None:
        if document.thumbnail:
            document.thumbnail.delete(save=False)
        document.thumbnail = ""

    @transaction.atomic
    def replace_file(self, document: Document, new_file: File) -> Document:
        current = Document.objects.get(pk=document.pk)  # file fields as stored, before the service changed them
        current_meta = (current.original_filename, current.file_size, current.content_type, current.checksum)
        snapshot = Document(pk=current.pk, file=current.file.name, version=current.version, uploaded_at=current.uploaded_at)
        snapshot.original_filename, snapshot.file_size, snapshot.content_type, snapshot.checksum = current_meta
        self._archive_current_file(snapshot)

        self._drop_thumbnail(document)
        document.file = new_file
        document.version = current.version + 1
        document.save()
        return document

    @transaction.atomic
    def restore_version(self, document: Document, version: DocumentVersion) -> Document:
        self._archive_current_file(document)
        self._drop_thumbnail(document)
        with version.file.open("rb") as handle:
            data = handle.read()
        document.file.save(version.original_filename, ContentFile(data), save=False)  # a fresh copy
        document.original_filename = version.original_filename
        document.file_size = version.file_size
        document.content_type = version.content_type
        document.checksum = version.checksum
        document.version = F("version") + 1
        document.save()
        document.refresh_from_db()
        return document

    def attach_thumbnail(self, document: Document, name: str, content: bytes) -> Document:
        self._drop_thumbnail(document)
        document.thumbnail.save(name, ContentFile(content), save=False)
        document.save(update_fields=["thumbnail"])
        return document

    def trash(self, document: Document) -> Document:
        document.deleted_at = timezone.now()
        document.save(update_fields=["deleted_at"])
        return document

    def restore(self, document: Document) -> Document:
        document.deleted_at = None
        document.save(update_fields=["deleted_at"])
        return document

    def purge(self, document: Document) -> None:
        storage = document.file.storage
        names = [document.file.name, document.thumbnail.name if document.thumbnail else ""]
        names += [v.file.name for v in document.versions.all()]
        document.delete()  # versions and jobs go with it (CASCADE); activity keeps its text
        for name in filter(None, names):
            storage.delete(name)


class PostgresDocumentRepository(DjangoDocumentRepository):
    """
    Same interface, smarter search: PostgreSQL full-text search over the title,
    description, file name and the text the worker extracted from inside the
    file. Results are ranked and come with a highlighted snippet.
    """

    OPEN, CLOSE = "[[[", "]]]"  # placeholder marks, swapped for <mark> after escaping

    def search(self, query: str = "", category_id: int | None = None, sort: str = "newest") -> list[Document]:
        if not query:
            return super().search(query, category_id, sort)

        from django.contrib.postgres.search import SearchHeadline, SearchQuery, SearchRank, SearchVector

        vector = (
            SearchVector("title", weight="A", config="english")
            + SearchVector("original_filename", weight="A", config="english")
            + SearchVector("description", weight="B", config="english")
            + SearchVector("extracted_text", weight="C", config="english")
        )
        ts_query = SearchQuery(query, search_type="websearch", config="english")
        qs = (
            self._active()
            .annotate(search=vector, rank=SearchRank(vector, ts_query))
            .filter(Q(search=ts_query) | self._text_filter(query))
            .annotate(headline=SearchHeadline(
                "extracted_text", ts_query, config="english",
                start_sel=self.OPEN, stop_sel=self.CLOSE, max_words=22, min_words=10, max_fragments=1,
            ))
        )
        if category_id:
            qs = qs.filter(category_id=category_id)
        ordering = ["-rank", "-uploaded_at"] if sort == "relevance" else [SORT_OPTIONS.get(sort, "-uploaded_at")]
        results = list(qs.order_by(*ordering, "-id"))
        for doc in results:
            headline = doc.headline or ""
            if self.OPEN in headline:
                html = escape(" ".join(headline.split()))
                doc.snippet = mark_safe(html.replace(self.OPEN, "<mark>").replace(self.CLOSE, "</mark>"))
            else:
                doc.snippet = make_snippet(doc.extracted_text, query)
        return results


def document_repository() -> DocumentRepository:
    """Factory: full-text search on PostgreSQL, plain matching elsewhere (SQLite fallback)."""
    if connection.vendor == "postgresql":
        return PostgresDocumentRepository()
    return DjangoDocumentRepository()


class DjangoCategoryRepository(CategoryRepository):
    def list_all(self) -> list[Category]:
        active = Q(documents__deleted_at__isnull=True)
        return list(
            Category.objects.annotate(
                document_count=Count("documents", filter=active),
                total_size=Sum("documents__file_size", filter=active),
            ).order_by("name")
        )

    def get_by_id(self, category_id: int) -> Category | None:
        return Category.objects.filter(pk=category_id).first()

    def exists_by_name(self, name: str) -> bool:
        return Category.objects.filter(name__iexact=name).exists()

    def add(self, category: Category) -> Category:
        category.save()
        return category

    def delete(self, category: Category) -> None:
        category.delete()  # documents keep existing; their category becomes NULL


class DjangoActivityRepository(ActivityRepository):
    def add(self, activity: Activity) -> Activity:
        activity.save()
        return activity

    def for_document(self, document_id: int, limit: int = 50) -> list[Activity]:
        return list(Activity.objects.filter(document_id=document_id)[:limit])

    def recent(self, limit: int = 20) -> list[Activity]:
        return list(Activity.objects.all()[:limit])


class DjangoJobRepository(JobRepository):
    def enqueue(self, document_id: int) -> Job:
        existing = Job.objects.filter(document_id=document_id, state=Job.State.QUEUED).first()
        if existing:
            return existing
        Document.objects.filter(pk=document_id).update(status=Document.Status.QUEUED)
        return Job.objects.create(document_id=document_id)

    def claim_next(self, worker: str) -> Job | None:
        with transaction.atomic():
            # SKIP LOCKED: two workers never take the same job (ignored on SQLite, which has one writer)
            job = (
                Job.objects.select_for_update(skip_locked=True)
                .filter(state=Job.State.QUEUED)
                .order_by("created_at", "id")
                .first()
            )
            if job is None:
                return None
            job.state = Job.State.RUNNING
            job.worker = worker
            job.attempts += 1
            job.started_at = timezone.now()
            job.save()
            Document.objects.filter(pk=job.document_id).update(status=Document.Status.PROCESSING)
        return Job.objects.select_related("document").get(pk=job.pk)

    def complete(self, job: Job) -> None:
        Job.objects.filter(pk=job.pk).update(state=Job.State.DONE, finished_at=timezone.now(), error="")

    def fail(self, job: Job, error: str) -> None:
        Job.objects.filter(pk=job.pk).update(state=Job.State.FAILED, finished_at=timezone.now(), error=error[:255])

    def counts(self) -> dict:
        rows = Job.objects.values("state").annotate(n=Count("id"))
        counts = {state: 0 for state in Job.State.values}
        counts.update({row["state"]: row["n"] for row in rows})
        return counts

    def requeue_stale(self, older_than: datetime) -> int:
        stale = Job.objects.filter(state=Job.State.RUNNING, started_at__lt=older_than)
        Document.objects.filter(jobs__in=stale).update(status=Document.Status.QUEUED)
        return stale.update(state=Job.State.QUEUED, worker="")


class DjangoWorkerRepository(WorkerRepository):
    def beat(self, name: str, started_at: datetime, jobs_done: int) -> None:
        WorkerHeartbeat.objects.update_or_create(
            name=name, defaults={"started_at": started_at, "last_seen": timezone.now(), "jobs_done": jobs_done},
        )

    def alive(self, since: datetime) -> list[WorkerHeartbeat]:
        return list(WorkerHeartbeat.objects.filter(last_seen__gte=since))

    def remove(self, name: str) -> None:
        WorkerHeartbeat.objects.filter(name=name).delete()
