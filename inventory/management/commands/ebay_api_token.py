from django.contrib.auth.models import Permission, User
from django.core.management.base import BaseCommand
from rest_framework.authtoken.models import Token

USERNAME = "ebay-manager"


class Command(BaseCommand):
    help = (
        "Create (or show) the API token the eBay manager site uses to read items and record "
        "eBay sales. The account can't sign in to the website."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset", action="store_true", help="Replace the token (the old one stops working)."
        )

    def handle(self, *args, reset=False, **options):
        user, created = User.objects.get_or_create(username=USERNAME)
        if created or user.has_usable_password():
            user.set_unusable_password()  # API only: no website sign-in
            user.save()
        add_order = Permission.objects.get(codename="add_order", content_type__app_label="inventory")
        user.user_permissions.add(add_order)
        if reset:
            Token.objects.filter(user=user).delete()
        token, new = Token.objects.get_or_create(user=user)
        self.stdout.write(f"{'New' if new else 'Existing'} token for {USERNAME}:")
        self.stdout.write(token.key)
        self.stdout.write("Put it in the eBay manager's .env as IMS_API_TOKEN. Don't share it anywhere else.")
