from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from .management.commands.seed_test_items import TEST_NOTE
from .models import Item, ModelCatalog


class SeedTestItemsTests(TestCase):
    def setUp(self):
        for n in range(5):
            ModelCatalog.objects.create(name=f"EP-{n}", from_vendor_catalog=True)
        ModelCatalog.objects.create(name="NOT-EPCOM")

    @override_settings(DEBUG=True)
    def test_makes_items_from_epcom_models_only(self):
        call_command("seed_test_items", "3", stdout=StringIO())
        items = Item.objects.all()
        self.assertEqual(items.count(), 3)
        self.assertTrue(all(i.notes == TEST_NOTE and i.location for i in items))
        self.assertNotIn("NOT-EPCOM", {i.model_name for i in items})

    @override_settings(DEBUG=True)
    def test_says_when_there_are_fewer_models_than_asked(self):
        out = StringIO()
        call_command("seed_test_items", "50", stdout=out)
        self.assertEqual(Item.objects.count(), 5)
        self.assertIn("Only 5 EPCOM models", out.getvalue())

    def test_refuses_without_debug(self):
        with self.assertRaises(CommandError):
            call_command("seed_test_items", "3", stdout=StringIO())
        self.assertFalse(Item.objects.exists())
