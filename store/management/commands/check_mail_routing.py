import os
import re
from email.utils import parseaddr

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Check effective mail routing and display non-secret deployment diagnostics without sending mail."

    def handle(self, *args, **options):
        sender = parseaddr(settings.DEFAULT_FROM_EMAIL)[1]
        corporate_sender = sender == settings.TIMEWEB_EMAIL_ADDRESS
        corporate_recipient = settings.MANAGER_EMAIL == settings.TIMEWEB_EMAIL_ADDRESS
        if settings.EMAIL_PROVIDER == "timeweb" and not (corporate_sender and corporate_recipient):
            raise CommandError("Timeweb must use the corporate mailbox for sender and service notifications.")
        revision = os.environ.get("VERCEL_GIT_COMMIT_SHA", "")
        self.stdout.write(f"Mail provider: {settings.EMAIL_PROVIDER}")
        self.stdout.write(f"Corporate sender: {'yes' if corporate_sender else 'no'}")
        self.stdout.write(f"Corporate manager recipient: {'yes' if corporate_recipient else 'no'}")
        if re.fullmatch(r"[a-fA-F0-9]{7,64}", revision):
            self.stdout.write(f"Deployment commit: {revision}")
