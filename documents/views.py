"""
Views (controllers): read the HTTP request, call a service, render a response.

Notice that no view imports `Document.objects` or `Category.objects`.
All data access is delegated: View -> Service -> Repository -> Database.
"""
from django.conf import settings
from django.contrib import messages
from django.db import DatabaseError, connection
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .forms import CategoryForm, DocumentForm
from .repositories import SORT_OPTIONS
from .services import (
    ALLOWED_EXTENSIONS,
    TRASH_RETENTION_DAYS,
    CategoryService,
    DocumentService,
    DuplicateError,
    NotFoundError,
    QueueService,
    ValidationError,
)


def _parse_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _wants_json(request) -> bool:
    """True for the drag-and-drop uploader, which posts with XMLHttpRequest to show progress."""
    return request.headers.get("x-requested-with") == "XMLHttpRequest"


def _form_errors(form) -> dict:
    return {field: [str(e) for e in errors] for field, errors in form.errors.items()}


def _get_document_or_404(service: DocumentService, pk: int, include_trashed: bool = False):
    try:
        return service.get_document(pk, include_trashed=include_trashed)
    except NotFoundError as exc:
        raise Http404(str(exc))


def _safe_next(request, fallback: str) -> str:
    target = request.POST.get("next") or request.GET.get("next")
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return target
    return fallback


def _upload_context(form, mode: str, service: DocumentService, **extra) -> dict:
    return {
        "form": form,
        "mode": mode,
        "max_upload_mb": settings.MAX_UPLOAD_SIZE_MB,
        "max_upload_bytes": service.max_upload_bytes,
        "allowed_extensions": ",".join(sorted(ALLOWED_EXTENSIONS)),
        **extra,
    }


def _pane_context(service: DocumentService, document) -> dict:
    return {
        "selected": document,
        "versions": service.versions(document),
        "activity": service.activity_for(document, limit=30),
    }


def _duplicate_json(existing) -> dict:
    return {
        "id": existing.pk,
        "ref": existing.ref,
        "title": existing.title,
        "trashed": existing.is_trashed,
        "url": reverse("trash") if existing.is_trashed else reverse("document_detail", args=[existing.pk]),
    }


# --- Records: the three-pane workspace --------------------------------------
@require_GET
def records(request, pk: int | None = None):
    """
    Folders | record list | selected record.
    `/` and `/documents/` show the list; `/documents/<pk>/` shows the same list with
    that record open in the right-hand pane. Filters live in the query string.
    """
    service = DocumentService()
    query = request.GET.get("q", "").strip()
    folder_id = _parse_int(request.GET.get("folder"))
    sort = request.GET.get("sort") or ("relevance" if query else "newest")
    if sort not in SORT_OPTIONS or (sort == "relevance" and not query):
        sort = "newest"

    folders = CategoryService().list_categories()
    current_folder = next((f for f in folders if f.id == folder_id), None)
    selected = _get_document_or_404(service, pk) if pk else None
    filtered = bool(query or current_folder)

    context = {
        "documents": service.list_documents(query=query, category_id=folder_id, sort=sort),
        "current_folder": current_folder,
        "query": query,
        "sort": sort,
        "filtered": filtered,
        "querystring": request.GET.urlencode(),
        # The overview only appears on the unfiltered archive with nothing open
        "overview": service.dashboard() if not selected and not filtered else None,
        "selected": None,
    }
    if selected:
        context.update(_pane_context(service, selected))
    return render(request, "documents/records.html", context)


@require_GET
def document_pane(request, pk: int):
    """Just the right-hand pane, fetched by JavaScript when a row is selected."""
    service = DocumentService()
    document = _get_document_or_404(service, pk)
    return render(request, "documents/partials/pane_document.html", _pane_context(service, document))


@require_GET
def overview_pane(request):
    return render(request, "documents/partials/pane_overview.html", {"overview": DocumentService().dashboard()})


# --- Filing and editing ------------------------------------------------------
@require_http_methods(["GET", "POST"])
def document_upload(request):
    service = DocumentService()
    categories = CategoryService().list_categories()
    initial = {"category": _parse_int(request.GET.get("folder"))}
    form = DocumentForm(request.POST or None, request.FILES or None, categories=categories, initial=initial)
    duplicate = None

    if request.method == "POST":
        if form.is_valid():
            try:
                document = service.upload_document(
                    title=form.cleaned_data["title"],
                    description=form.cleaned_data["description"],
                    category_id=form.cleaned_data["category"],
                    uploaded_file=form.cleaned_data["file"],
                    allow_duplicate=form.cleaned_data["allow_duplicate"],
                )
            except DuplicateError as exc:
                duplicate = exc.existing
                if _wants_json(request):
                    return JsonResponse({"ok": False, "errors": {"__all__": [str(exc)]},
                                         "duplicate": _duplicate_json(exc.existing)}, status=409)
                form.add_error(None, str(exc))
            except ValidationError as exc:
                form.add_error(None, str(exc))
            else:
                url = reverse("document_detail", args=[document.pk])
                if _wants_json(request):  # drop-anywhere queue: no flash message per file
                    return JsonResponse({"ok": True, "id": document.pk, "redirect": url})
                messages.success(request, f"Filed “{document.title}” as {document.ref}.")
                return redirect(url)
        if _wants_json(request):
            return JsonResponse({"ok": False, "errors": _form_errors(form)}, status=400)

    return render(request, "documents/document_form.html",
                  _upload_context(form, "upload", service, duplicate=duplicate))


@require_http_methods(["GET", "POST"])
def document_edit(request, pk: int):
    service = DocumentService()
    document = _get_document_or_404(service, pk)
    categories = CategoryService().list_categories()
    initial = {
        "title": document.title,
        "description": document.description,
        "category": document.category_id,
    }
    form = DocumentForm(
        request.POST or None, request.FILES or None,
        initial=initial, categories=categories, file_required=False,
    )

    if request.method == "POST":
        if form.is_valid():
            try:
                old_version = document.version
                document = service.update_document(
                    pk,
                    title=form.cleaned_data["title"],
                    description=form.cleaned_data["description"],
                    category_id=form.cleaned_data["category"],
                    new_file=form.cleaned_data.get("file"),
                )
            except ValidationError as exc:
                form.add_error(None, str(exc))
            else:
                if document.version != old_version:
                    messages.success(request, f"{document.ref} now at version {document.version}. "
                                              f"Version {old_version} is kept in its history.")
                else:
                    messages.success(request, f"{document.ref} updated.")
                url = reverse("document_detail", args=[pk])
                return JsonResponse({"ok": True, "id": pk, "redirect": url}) if _wants_json(request) else redirect(url)
        if _wants_json(request):
            return JsonResponse({"ok": False, "errors": _form_errors(form)}, status=400)

    return render(request, "documents/document_form.html", _upload_context(
        form, "edit", service, document=document, versions=service.versions(document)))


# --- Trash -------------------------------------------------------------------
@require_http_methods(["GET", "POST"])
def document_delete(request, pk: int):
    """Moves the record to the trash (soft delete). GET shows a no-JavaScript confirmation page."""
    service = DocumentService()
    document = _get_document_or_404(service, pk)
    if request.method == "POST":
        service.delete_document(pk)
        messages.success(request, f"Moved {document.ref} “{document.title}” to the trash.",
                         extra_tags=f"restore:{pk}")
        return redirect(_safe_next(request, reverse("records")))
    return render(request, "documents/document_confirm_delete.html", {"document": document})


@require_POST
def document_restore(request, pk: int):
    service = DocumentService()
    document = _get_document_or_404(service, pk, include_trashed=True)
    service.restore_document(pk)
    messages.success(request, f"Restored {document.ref} “{document.title}”.")
    return redirect(_safe_next(request, reverse("document_detail", args=[pk])))


@require_POST
def document_purge(request, pk: int):
    service = DocumentService()
    try:
        document = service.purge_document(pk)
    except NotFoundError as exc:
        raise Http404(str(exc))
    except ValidationError as exc:
        messages.error(request, str(exc))
        return redirect("trash")
    messages.success(request, f"{document.ref} “{document.title}” and its files are gone for good.")
    return redirect("trash")


@require_GET
def trash_list(request):
    service = DocumentService()
    return render(request, "documents/trash.html", {
        "documents": service.trash(),
        "retention_days": TRASH_RETENTION_DAYS,
    })


@require_POST
def trash_empty(request):
    count = DocumentService().empty_trash()
    messages.success(request, f"Emptied the trash: {count} record{'s' if count != 1 else ''} removed for good."
                     if count else "The trash was already empty.")
    return redirect("trash")


# --- Files ---------------------------------------------------------------------
def _serve(field, filename: str, content_type: str, as_attachment: bool) -> FileResponse:
    try:
        handle = field.open("rb")
    except (FileNotFoundError, ValueError):
        raise Http404("The file is missing from storage.")
    return FileResponse(handle, as_attachment=as_attachment, filename=filename, content_type=content_type or None)


@require_GET
def document_download(request, pk: int):
    document = _get_document_or_404(DocumentService(), pk, include_trashed=True)
    return _serve(document.file, document.original_filename, document.content_type, as_attachment=True)


@require_GET
@xframe_options_sameorigin  # allow our own quick-look pop-up (iframe) to embed the file
def document_preview(request, pk: int):
    document = _get_document_or_404(DocumentService(), pk, include_trashed=True)
    if not document.is_previewable:
        return redirect("document_download", pk=pk)
    return _serve(document.file, document.original_filename, document.content_type, as_attachment=False)


@require_GET
def document_thumbnail(request, pk: int):
    document = _get_document_or_404(DocumentService(), pk, include_trashed=True)
    if not document.thumbnail:
        raise Http404("No thumbnail yet.")
    response = _serve(document.thumbnail, f"{document.ref}.png", "image/png", as_attachment=False)
    response["Cache-Control"] = "private, max-age=86400"  # the URL changes with each version (?v=)
    return response


@require_GET
def version_download(request, pk: int, number: int):
    service = DocumentService()
    document = _get_document_or_404(service, pk, include_trashed=True)
    try:
        version = service.get_version(document, number)
    except NotFoundError as exc:
        raise Http404(str(exc))
    return _serve(version.file, version.original_filename, version.content_type, as_attachment=True)


@require_POST
def version_restore(request, pk: int, number: int):
    service = DocumentService()
    _get_document_or_404(service, pk)
    try:
        document = service.restore_version(pk, number)
    except NotFoundError as exc:
        raise Http404(str(exc))
    messages.success(request, f"Version {number} is back as version {document.version} of {document.ref}.")
    return redirect("document_detail", pk=pk)


# --- Activity ------------------------------------------------------------------
@require_GET
def activity_list(request):
    return render(request, "documents/activity.html", {"activity": DocumentService().recent_activity(200)})


# --- Folders -------------------------------------------------------------------
@require_http_methods(["GET", "POST"])
def category_list(request):
    service = CategoryService()
    form = CategoryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            category = service.create_category(form.cleaned_data["name"], form.cleaned_data["description"])
        except ValidationError as exc:
            form.add_error("name", str(exc))
        else:
            messages.success(request, f"Folder “{category.name}” created.")
            return redirect("category_list")
    return render(request, "documents/category_list.html", {
        "form": form,
        "categories": service.list_categories(),
    })


@require_POST
def category_delete(request, pk: int):
    try:
        name = CategoryService().delete_category(pk)
    except NotFoundError as exc:
        raise Http404(str(exc))
    messages.success(request, f"Folder “{name}” removed. Its records are kept, now unfiled.")
    return redirect("category_list")


# --- Health check (web container -> database, and the worker queue) ------------
@require_GET
def health(request):
    db = settings.DATABASES["default"]
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        connected, error = True, None
    except Exception as exc:  # noqa: BLE001 - report any DB failure
        connected, error = False, str(exc)

    payload = {
        "status": "ok" if connected else "error",
        "database": {
            "engine": connection.vendor,
            "name": str(db["NAME"]),
            "host": db.get("HOST") or "local file",
            "connected": connected,
        },
    }
    if connected:
        try:
            payload["documents_stored"] = DocumentService().dashboard_stats()["count"]
            payload["queue"] = QueueService().status()
        except DatabaseError as exc:  # tables missing before the first migration
            payload["database"]["error"] = str(exc)
    if error:
        payload["database"]["error"] = error
    return JsonResponse(payload, status=200 if connected else 503)
