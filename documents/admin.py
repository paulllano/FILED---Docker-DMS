from django.contrib import admin

from .models import Activity, Category, Document, DocumentVersion, Job, WorkerHeartbeat


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "created_at")
    search_fields = ("name",)


class VersionInline(admin.TabularInline):
    model = DocumentVersion
    extra = 0
    readonly_fields = ("number", "original_filename", "file_size", "checksum", "replaced_at")


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("ref", "title", "category", "original_filename", "file_size", "version", "status", "uploaded_at", "deleted_at")
    list_filter = ("category", "status", ("deleted_at", admin.EmptyFieldListFilter))
    search_fields = ("title", "description", "original_filename", "checksum")
    readonly_fields = ("checksum", "extracted_text", "processed_at", "processing_error")
    inlines = [VersionInline]


@admin.register(Activity)
class ActivityAdmin(admin.ModelAdmin):
    list_display = ("created_at", "document_ref", "event", "summary", "actor")
    list_filter = ("event", "actor")
    search_fields = ("document_ref", "document_title", "summary")


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = ("id", "document", "state", "worker", "attempts", "created_at", "finished_at", "error")
    list_filter = ("state", "worker")


@admin.register(WorkerHeartbeat)
class WorkerHeartbeatAdmin(admin.ModelAdmin):
    list_display = ("name", "started_at", "last_seen", "jobs_done")
