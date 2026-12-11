"""The system was renamed from DocuVault to FILED.: record numbers changed from DV-0024 to FL-0024.
Activity lines store the number as text, so the ones already written are updated here."""
from django.db import migrations
from django.db.models import Value
from django.db.models.functions import Replace


def rename(apps, old, new):
    Activity = apps.get_model("documents", "Activity")
    Activity.objects.filter(document_ref__startswith=old).update(document_ref=Replace("document_ref", Value(old), Value(new)))
    Activity.objects.filter(summary__contains=old).update(summary=Replace("summary", Value(old), Value(new)))


def forwards(apps, schema_editor):
    rename(apps, "DV-", "FL-")


def backwards(apps, schema_editor):
    rename(apps, "FL-", "DV-")


class Migration(migrations.Migration):
    dependencies = [("documents", "0002_archive_features")]
    operations = [migrations.RunPython(forwards, backwards)]
