import logging
import re

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction


logger = logging.getLogger(__name__)
_LEGACY_CONTACT = re.compile(r"(?<![\w.+@-])(?:info|b2b|no-reply)@pakline\.ru(?![\w+@-]|\.[\w-])", re.IGNORECASE)


def public_mail_text(value):
    if settings.EMAIL_PROVIDER != "timeweb":
        return value
    return _LEGACY_CONTACT.sub(settings.TIMEWEB_EMAIL_ADDRESS, value)


def notify_manager(subject, message):
    if not settings.MANAGER_EMAIL:
        return
    if send_mail(subject, message, None, [settings.MANAGER_EMAIL], fail_silently=False) != 1:
        raise RuntimeError("Email backend did not accept the message")


def notify_manager_safely(subject, message):
    def send_after_commit():
        try:
            notify_manager(subject, message)
        except Exception:
            logger.error("Manager notification could not be sent")

    transaction.on_commit(send_after_commit)
