from django.core.management.base import BaseCommand

from documents.services import CategoryService

DEFAULT_CATEGORIES = ["Reports", "Memos", "Contracts", "Forms", "Receipts"]


class Command(BaseCommand):
    help = "Create the starter document categories (safe to run many times)."

    def handle(self, *args, **options):
        created = CategoryService().ensure_defaults(DEFAULT_CATEGORIES)
        self.stdout.write(self.style.SUCCESS(f"Default categories ready ({created} new)."))
