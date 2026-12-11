"""
Domain models (database tables).

Models only describe the data. They are never queried directly from views or
services: all reads and writes go through the repositories in `repositories.py`.
"""
import os

from django.db import models

# File "kind" drives the colour-coded type labels in the UI.
KIND_BY_EXTENSION = {
    ".pdf": "pdf",
    ".doc": "doc", ".docx": "doc",
    ".xls": "sheet", ".xlsx": "sheet", ".csv": "sheet",
    ".ppt": "slide", ".pptx": "slide",
    ".png": "image", ".jpg": "image", ".jpeg": "image", ".gif": "image",
    ".txt": "text",
    ".zip": "archive",
}

# Which files the browser can display inline, and how (iframe vs <img>).
PREVIEW_TYPE_BY_EXTENSION = {
    ".pdf": "pdf",
    ".png": "image", ".jpg": "image", ".jpeg": "image", ".gif": "image",
    ".txt": "text",
}


def extension_of(filename: str) -> str:
    return os.path.splitext(filename or "")[1].lower()


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"

    def __str__(self) -> str:
        return self.name


class Document(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"          # waiting for the worker container
        PROCESSING = "processing", "Processing"
        READY = "ready", "Ready"              # text extracted, thumbnail made
        FAILED = "failed", "Failed"           # the worker could not read the file

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,  # deleting a category keeps its documents
        null=True,
        blank=True,
        related_name="documents",
    )
    file = models.FileField(upload_to="documents/%Y/%m/")
    original_filename = models.CharField(max_length=255)
    file_size = models.PositiveBigIntegerField(default=0)  # bytes
    content_type = models.CharField(max_length=100, blank=True)
    checksum = models.CharField(max_length=64, blank=True, db_index=True)  # SHA-256, finds duplicates
    version = models.PositiveIntegerField(default=1)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Trash (soft delete): a trashed record keeps its row and file until purged.
    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)

    # Filled in by the worker container
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    extracted_text = models.TextField(blank=True)
    page_count = models.PositiveIntegerField(null=True, blank=True)
    thumbnail = models.FileField(upload_to="thumbnails/", blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    processing_error = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-uploaded_at"]

    def __str__(self) -> str:
        return self.title

    @property
    def ref(self) -> str:
        return f"FL-{self.pk:04d}" if self.pk else "FL-----"

    @property
    def extension(self) -> str:
        return extension_of(self.original_filename)

    @property
    def kind(self) -> str:
        return KIND_BY_EXTENSION.get(self.extension, "file")

    @property
    def preview_type(self) -> str | None:
        return PREVIEW_TYPE_BY_EXTENSION.get(self.extension)

    @property
    def is_previewable(self) -> bool:
        return self.preview_type is not None

    @property
    def is_trashed(self) -> bool:
        return self.deleted_at is not None

    @property
    def is_processing(self) -> bool:
        return self.status in (self.Status.QUEUED, self.Status.PROCESSING)

    @property
    def excerpt(self) -> str:
        """First lines of the extracted text, for the index-card preview."""
        return self.extracted_text[:600]

    PREVIEW_LIMIT = 20000

    @property
    def preview_text(self) -> str:
        """The text shown when the preview card is expanded ("See more")."""
        return self.extracted_text[:self.PREVIEW_LIMIT]

    @property
    def preview_truncated(self) -> bool:
        return len(self.extracted_text) > self.PREVIEW_LIMIT

    @property
    def preview_is_long(self) -> bool:
        """True when the text runs past the collapsed card (about 12 wrapped lines)."""
        lines = 0
        for line in self.extracted_text[:3000].splitlines():
            lines += max(1, -(-len(line) // 60))
            if lines > 12:
                return True
        return False


class DocumentVersion(models.Model):
    """An earlier file of a record. Created when a file is replaced, so nothing is lost."""

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    file = models.FileField(upload_to="versions/%Y/%m/")
    original_filename = models.CharField(max_length=255)
    file_size = models.PositiveBigIntegerField(default=0)
    content_type = models.CharField(max_length=100, blank=True)
    checksum = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField()  # when this file was first filed
    replaced_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-number"]
        constraints = [models.UniqueConstraint(fields=["document", "number"], name="unique_version_per_document")]

    def __str__(self) -> str:
        return f"{self.document_id} v{self.number}"

    @property
    def extension(self) -> str:
        return extension_of(self.original_filename)


class Activity(models.Model):
    """One line of the audit trail. Written by the ActivityLogger observer, never by views."""

    document = models.ForeignKey(Document, on_delete=models.SET_NULL, null=True, blank=True, related_name="activity")
    document_ref = models.CharField(max_length=12, blank=True)   # kept after the record is purged
    document_title = models.CharField(max_length=200, blank=True)
    event = models.CharField(max_length=40)
    summary = models.CharField(max_length=255)
    actor = models.CharField(max_length=100, blank=True)          # "web" or a worker's container name
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name_plural = "activity"

    def __str__(self) -> str:
        return f"{self.document_ref} {self.event}"


class Job(models.Model):
    """Background work for the worker container. The queue is this table (no extra broker)."""

    class State(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="jobs")
    state = models.CharField(max_length=10, choices=State.choices, default=State.QUEUED, db_index=True)
    attempts = models.PositiveIntegerField(default=0)
    worker = models.CharField(max_length=100, blank=True)
    error = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self) -> str:
        return f"job {self.pk} ({self.state})"


class WorkerHeartbeat(models.Model):
    """Each worker container updates its row every few seconds, so the web app knows it is alive."""

    name = models.CharField(max_length=100, primary_key=True)  # container hostname
    started_at = models.DateTimeField()
    last_seen = models.DateTimeField()
    jobs_done = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name
