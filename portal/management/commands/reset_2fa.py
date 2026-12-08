from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from portal.models import TotpDevice


class Command(BaseCommand):
    help = "Remove a user's two-factor device (lost phone). They enrol again at next sign-in."

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, *args, **opts):
        user = get_user_model().objects.filter(username=opts["username"]).first()
        if user is None:
            raise CommandError("No such user.")
        deleted, _ = TotpDevice.objects.filter(user=user).delete()
        self.stdout.write(f"2FA reset for {user.username}." if deleted else "That user had no 2FA device.")
