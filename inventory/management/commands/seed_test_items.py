"""Create fake stock for end-to-end testing: real EPCOM model names, made-up
quantities, statuses and shelves. Dev only -- refuses to run unless
DJANGO_DEBUG=True, so it can't fill the real inventory with test items.

Every item it makes has TEST_NOTE in its notes, so they're easy to find
(search "seed_test_items") and remove after the test run.
"""

import random

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from inventory.models import Item, Location, ModelCatalog

TEST_NOTE = "Test item made by seed_test_items -- safe to delete."
# Some 0s and 1s on purpose: they cover the out-of-stock and last-unit cases.
QUANTITIES = [0, 1, 1, 2, 2, 3, 4, 5, 8, 10]
STATUSES = ["ACTIVE"] * 6 + ["PARTS", "PARTS", "REPAIR", "REVIEW"]
SHELVES = [("A", "1"), ("A", "2"), ("B", "1"), ("B", "3"), ("C", "2")]


class Command(BaseCommand):
    help = "Create COUNT test items from the EPCOM model list (dev only)."

    def add_arguments(self, parser):
        parser.add_argument("count", type=int, nargs="?", default=50)

    def handle(self, *args, count, **options):
        if not settings.DEBUG:
            raise CommandError("Test items only go in a dev copy: set DJANGO_DEBUG=True.")
        # Models with a suggested category first, so most items have a category.
        epcom = ModelCatalog.objects.filter(from_vendor_catalog=True).order_by("?")
        models = list(epcom.filter(suggested_subsubcategory__isnull=False)[:count])
        models += epcom.filter(suggested_subsubcategory__isnull=True)[: count - len(models)]
        if not models:
            raise CommandError(
                "The EPCOM model list is empty. Run import_epcom_catalog or seed_epcom_models first."
            )
        locations = [
            Location.objects.get_or_create(building="Test warehouse", aisle=aisle, shelf=shelf)[0]
            for aisle, shelf in SHELVES
        ]
        for model in models:
            Item.objects.create(
                model_name=model.name,
                quantity=random.choice(QUANTITIES),
                price=model.vendor_list_price,
                subsubcategory=model.suggested_subsubcategory,
                status=random.choice(STATUSES),
                location=random.choice(locations),
                notes=TEST_NOTE,
            )
        self.stdout.write(self.style.SUCCESS(f"Made {len(models)} test items."))
        if len(models) < count:
            self.stdout.write(
                self.style.WARNING(f"Only {len(models)} EPCOM models were available, not {count}.")
            )
