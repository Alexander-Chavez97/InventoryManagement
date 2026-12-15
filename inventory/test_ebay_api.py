"""The eBay manager's access: token login, item reads, and recording eBay sales as orders."""

from io import StringIO

from django.contrib.auth.models import Permission, User
from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from .models import Item, Order, OrderLine

URL = "/api/ebay-orders/"


def sale(*lines, order_id="12-34567-89012"):
    return {
        "ebay_order_id": order_id,
        "lines": [{"line_item_id": lid, "item_id": item_id, "quantity": qty} for lid, item_id, qty in lines],
    }


class EbayTokenCommandTests(TestCase):
    def run_command(self, *args):
        out = StringIO()
        call_command("ebay_api_token", *args, stdout=out)
        return out.getvalue()

    def test_creates_an_api_only_user_with_a_token(self):
        out = self.run_command()
        user = User.objects.get(username="ebay-manager")
        token = Token.objects.get(user=user)
        self.assertIn(token.key, out)
        self.assertFalse(user.has_usable_password())  # can't sign in to the website
        self.assertTrue(user.has_perm("inventory.add_order"))
        self.assertFalse(user.is_staff)

    def test_running_again_keeps_the_token_unless_reset(self):
        self.run_command()
        first = Token.objects.get().key
        self.run_command()
        self.assertEqual(Token.objects.get().key, first)
        self.run_command("--reset")
        self.assertNotEqual(Token.objects.get().key, first)

    def test_token_reads_items(self):
        self.run_command()
        Item.objects.create(model_name="IC-F52D", status="ACTIVE", quantity=6)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.get().key}")
        response = client.get("/api/items/", {"q": "f52"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["results"][0]["quantity"], 6)

    def test_api_user_cannot_use_the_website(self):
        self.run_command()
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.get().key}")
        response = client.get("/")  # token auth is for /api/ only
        self.assertEqual(response.status_code, 302)


class EbayOrderTests(TestCase):
    def setUp(self):
        self.api_user = User.objects.create_user("ebay-manager")
        self.api_user.user_permissions.add(Permission.objects.get(codename="add_order"))
        self.client = APIClient()
        self.client.force_authenticate(self.api_user)
        self.radio = Item.objects.create(model_name="IC-F52D", status="ACTIVE", quantity=6)
        self.camera = Item.objects.create(model_name="DS-2CD2347G2", status="ACTIVE", quantity=2)

    def test_sale_becomes_an_order_and_takes_stock(self):
        response = self.client.post(
            URL, sale(("L1", self.radio.pk, 2), ("L2", self.camera.pk, 1)), format="json"
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(sorted(response.data["recorded"]), ["L1", "L2"])
        order = Order.objects.get(order_number=response.data["order_number"])
        self.assertEqual(order.client_name, "eBay")
        self.assertEqual(order.job_reference, "eBay order 12-34567-89012")
        self.assertEqual(order.created_by, self.api_user)
        self.assertEqual(order.lines.count(), 2)
        self.radio.refresh_from_db()
        self.camera.refresh_from_db()
        self.assertEqual((self.radio.quantity, self.camera.quantity), (4, 1))
        self.assertEqual(mail.outbox, [])  # never emails anyone

    def test_sending_the_same_sale_again_changes_nothing(self):
        self.client.post(URL, sale(("L1", self.radio.pk, 2)), format="json")
        response = self.client.post(URL, sale(("L1", self.radio.pk, 2)), format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["already_recorded"], ["L1"])
        self.assertIsNone(response.data["order_number"])
        self.radio.refresh_from_db()
        self.assertEqual(self.radio.quantity, 4)
        self.assertEqual(Order.objects.count(), 1)

    def test_only_new_lines_are_recorded(self):
        self.client.post(URL, sale(("L1", self.radio.pk, 1)), format="json")
        response = self.client.post(
            URL, sale(("L1", self.radio.pk, 1), ("L2", self.camera.pk, 1)), format="json"
        )
        self.assertEqual(response.data["recorded"], ["L2"])
        self.assertEqual(response.data["already_recorded"], ["L1"])
        self.radio.refresh_from_db()
        self.assertEqual(self.radio.quantity, 5)

    def test_selling_more_than_in_stock_records_it_and_reports_the_shortfall(self):
        response = self.client.post(URL, sale(("L1", self.camera.pk, 5)), format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.data["short"],
            [{"line_item_id": "L1", "item_id": self.camera.pk, "sold": 5, "in_stock": 2}],
        )
        self.camera.refresh_from_db()
        self.assertEqual(self.camera.quantity, 0)
        order = Order.objects.get()
        self.assertEqual(order.lines.get().quantity_shipped, 5)  # what eBay actually sold
        self.assertIn("DS-2CD2347G2", order.notes)

    def test_unknown_item_records_nothing(self):
        response = self.client.post(
            URL, sale(("L1", self.radio.pk, 1), ("L2", 99999, 1)), format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("99999", response.data["detail"])
        self.assertFalse(Order.objects.exists())
        self.radio.refresh_from_db()
        self.assertEqual(self.radio.quantity, 6)

    def test_bad_input_is_refused(self):
        for body in ({}, sale(), sale(("L1", self.radio.pk, 0))):
            self.assertEqual(self.client.post(URL, body, format="json").status_code, 400)

    def test_needs_permission(self):
        plain = User.objects.create_user("clerk")
        client = APIClient()
        client.force_authenticate(plain)
        self.assertEqual(client.post(URL, sale(("L1", self.radio.pk, 1)), format="json").status_code, 403)
        self.assertIn(APIClient().post(URL, {}, format="json").status_code, (401, 403))

    def test_line_ids_are_unique_in_the_database(self):
        self.client.post(URL, sale(("L1", self.radio.pk, 1)), format="json")
        self.assertEqual(OrderLine.objects.filter(ebay_line_item_id="L1").count(), 1)
        # Normal orders have no eBay line id, and any number of them can be empty.
        self.assertFalse(OrderLine.objects.filter(ebay_line_item_id__isnull=True).exists())


class EbayCancelTests(TestCase):
    def setUp(self):
        api_user = User.objects.create_user("ebay-manager")
        api_user.user_permissions.add(Permission.objects.get(codename="add_order"))
        self.client = APIClient()
        self.client.force_authenticate(api_user)
        self.radio = Item.objects.create(model_name="IC-F52D", status="ACTIVE", quantity=6)
        self.camera = Item.objects.create(model_name="DS-2CD2347G2", status="ACTIVE", quantity=2)

    def cancel(self, *line_ids):
        return self.client.post(URL + "cancel/", {"line_item_ids": list(line_ids)}, format="json")

    def test_cancel_puts_stock_back_and_notes_the_order(self):
        self.client.post(URL, sale(("L1", self.radio.pk, 2), ("L2", self.camera.pk, 1)), format="json")
        response = self.cancel("L1", "L2")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["returned"], ["L1", "L2"])
        self.radio.refresh_from_db()
        self.camera.refresh_from_db()
        self.assertEqual((self.radio.quantity, self.camera.quantity), (6, 2))
        notes = Order.objects.get().notes
        self.assertIn("2 x IC-F52D put back", notes)
        self.assertIn("1 x DS-2CD2347G2 put back", notes)  # both lines' notes kept

    def test_cancelling_again_changes_nothing(self):
        self.client.post(URL, sale(("L1", self.radio.pk, 2)), format="json")
        self.cancel("L1")
        response = self.cancel("L1")
        self.assertEqual((response.data["returned"], response.data["already_returned"]), ([], ["L1"]))
        self.radio.refresh_from_db()
        self.assertEqual(self.radio.quantity, 6)

    def test_short_sale_only_returns_what_it_took(self):
        self.client.post(URL, sale(("L1", self.camera.pk, 5)), format="json")  # took 2 of 5
        self.cancel("L1")
        self.camera.refresh_from_db()
        self.assertEqual(self.camera.quantity, 2)

    def test_unknown_lines_are_reported_not_refused(self):
        response = self.cancel("NOPE")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["unknown"], ["NOPE"])

    def test_needs_permission(self):
        client = APIClient()
        client.force_authenticate(User.objects.create_user("clerk"))
        response = client.post(URL + "cancel/", {"line_item_ids": ["L1"]}, format="json")
        self.assertEqual(response.status_code, 403)
