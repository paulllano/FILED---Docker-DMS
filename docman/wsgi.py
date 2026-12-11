"""WSGI entry point used by Gunicorn inside the container."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "docman.settings")

application = get_wsgi_application()
