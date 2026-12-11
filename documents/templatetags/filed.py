from django import template
from django.urls import reverse
from django.utils.timesince import timesince

register = template.Library()

# Activity events -> the short stamp shown beside each line of the timeline
EVENT_STAMPS = {
    "document.filed": ("Filed", "ink"),
    "document.updated": ("Edited", "quiet"),
    "document.file_replaced": ("Replaced", "accent"),
    "document.version_restored": ("Rolled back", "accent"),
    "document.trashed": ("In trash", "accent"),
    "document.restored": ("Restored", "ok"),
    "document.purged": ("Removed", "accent"),
    "processing.done": ("Read", "ok"),
    "processing.failed": ("Unreadable", "accent"),
}


@register.filter
def ago(value):
    """Compact relative time: '3 hours' instead of '3 hours, 12 minutes'."""
    if not value:
        return ""
    return timesince(value, depth=1)


@register.filter
def ext_label(document):
    """'report.pdf' -> 'PDF' for file-type labels."""
    return (document.extension.lstrip(".").upper() or "FILE")[:4]


@register.filter
def folder_color(category):
    """Each folder keeps the same muted ink colour everywhere (sidebar, labels)."""
    return f"var(--f{category.pk % 6})" if category and category.pk else "var(--ink-3)"


@register.filter
def record_no(document):
    """Archive-style reference number: FL-0024."""
    return f"FL-{document.pk:04d}" if document and document.pk else "FL-----"


@register.filter
def thumb_url(document):
    """Thumbnail URL that changes with each version, so browsers never show a stale one."""
    if not document or not document.thumbnail:
        return ""
    return f"{reverse('document_thumbnail', args=[document.pk])}?v={document.version}"


@register.filter
def days_left(document):
    """Days until a trashed record is removed for good by the worker's housekeeping."""
    from django.utils import timezone

    from ..services import TRASH_RETENTION_DAYS

    if not document or not document.deleted_at:
        return ""
    return max(0, TRASH_RETENTION_DAYS - (timezone.now() - document.deleted_at).days)


@register.filter
def event_stamp(event_name):
    return EVENT_STAMPS.get(event_name, ("Noted", "quiet"))[0]


@register.filter
def event_tone(event_name):
    return EVENT_STAMPS.get(event_name, ("Noted", "quiet"))[1]
