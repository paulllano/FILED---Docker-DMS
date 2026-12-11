import socket

from django.conf import settings
from django.db import DatabaseError, connection

from .services import CategoryService, DocumentService, QueueService


def runtime_info(request):
    """Shown in the sidebar: proves which container and database served the page."""
    db = settings.DATABASES["default"]
    return {
        "runtime": {
            "hostname": socket.gethostname(),  # inside Docker this is the container ID
            "db_engine": connection.vendor,
            "db_host": db.get("HOST") or "local file",
        }
    }


def archive_nav(request):
    """Folder list, archive summary and worker status for the sidebar (via the services)."""
    try:
        return {
            "nav": {
                "folders": CategoryService().list_categories(),
                "summary": DocumentService().summary(),
                "queue": QueueService().status(),
            }
        }
    except DatabaseError:  # e.g. the db container is stopped: still render the page
        return {"nav": {"folders": [], "summary": None, "queue": None}}
