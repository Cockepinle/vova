from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Send a single SMTP test message to the corporate Timeweb mailbox."

    def handle(self, *args, **options):
        if settings.EMAIL_PROVIDER != "timeweb":
            raise CommandError("Сначала выберите EMAIL_PROVIDER=timeweb для этого процесса.")
        try:
            sent = send_mail(
                "Проверка почты сайта ООО «579»",
                "Тестовое сообщение для проверки отправки через Timeweb.",
                None,
                [settings.TIMEWEB_EMAIL_ADDRESS],
                fail_silently=False,
            )
        except Exception as error:
            raise CommandError(f"SMTP не принял письмо ({type(error).__name__}).") from None
        if sent != 1:
            raise CommandError("SMTP не подтвердил приём тестового письма.")
        self.stdout.write("SMTP принял письмо. Проверьте «Входящие» и «Спам» корпоративного ящика.")
