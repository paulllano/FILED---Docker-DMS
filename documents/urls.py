from django.urls import path

from . import views

urlpatterns = [
    # Three-pane workspace
    path("", views.records, name="records"),
    path("documents/", views.records, name="document_list"),
    path("documents/<int:pk>/", views.records, name="document_detail"),
    # Right-hand pane fragments (fetched by JS when the selection changes)
    path("documents/<int:pk>/pane/", views.document_pane, name="document_pane"),
    path("overview/pane/", views.overview_pane, name="overview_pane"),
    # Record actions
    path("documents/upload/", views.document_upload, name="document_upload"),
    path("documents/<int:pk>/edit/", views.document_edit, name="document_edit"),
    path("documents/<int:pk>/delete/", views.document_delete, name="document_delete"),
    path("documents/<int:pk>/restore/", views.document_restore, name="document_restore"),
    path("documents/<int:pk>/purge/", views.document_purge, name="document_purge"),
    path("documents/<int:pk>/download/", views.document_download, name="document_download"),
    path("documents/<int:pk>/preview/", views.document_preview, name="document_preview"),
    path("documents/<int:pk>/thumbnail/", views.document_thumbnail, name="document_thumbnail"),
    # Version history
    path("documents/<int:pk>/versions/<int:number>/download/", views.version_download, name="version_download"),
    path("documents/<int:pk>/versions/<int:number>/restore/", views.version_restore, name="version_restore"),
    # Trash, activity, folders
    path("trash/", views.trash_list, name="trash"),
    path("trash/empty/", views.trash_empty, name="trash_empty"),
    path("activity/", views.activity_list, name="activity"),
    path("categories/", views.category_list, name="category_list"),
    path("categories/<int:pk>/delete/", views.category_delete, name="category_delete"),
    # Machine-readable status (used by the sidebar and the Docker healthcheck)
    path("health/", views.health, name="health"),
]
