import json
import os
import smtplib
import ssl
import subprocess
import sys
from datetime import timedelta
from email.utils import parseaddr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.mail.backends.smtp import EmailBackend
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.views.debug import SafeExceptionReporterFilter

from .models import CartItem, Category, CustomerRequest, EmailVerificationCode, Order, Product, SiteSettings
from .notifications import notify_manager_safely


ADDRESS = "info@ooo579.ru"
SECRET_MARKER = "test-marker-not-a-real-credential"
TIMEWEB_ENV = {
    "TIMEWEB_EMAIL_HOST": "smtp.timeweb.ru",
    "TIMEWEB_EMAIL_PORT": "465",
    "TIMEWEB_EMAIL_USE_SSL": "True",
    "TIMEWEB_EMAIL_USE_TLS": "False",
    "TIMEWEB_EMAIL_HOST_USER": ADDRESS,
    "TIMEWEB_EMAIL_DEFAULT_FROM_EMAIL": ADDRESS,
    "TIMEWEB_EMAIL_MANAGER_EMAIL": ADDRESS,
    "TIMEWEB_EMAIL_TIMEOUT": "10",
}


class MailConfigurationTests(TestCase):
    def config(self, provider, password, **overrides):
        env = {
            **os.environ, **TIMEWEB_ENV, "DJANGO_SKIP_DOTENV": "1", "VERCEL": "", "DEBUG": "1", "DATABASE_URL": "",
            "EMAIL_PROVIDER": provider, "TIMEWEB_EMAIL_HOST_PASSWORD": password,
            "EMAIL_HOST": "previous.example.test", "EMAIL_PORT": "587", "EMAIL_USE_TLS": "1",
            "EMAIL_HOST_USER": "previous@example.test", "EMAIL_HOST_PASSWORD": "legacy-test-placeholder",
            "MANAGER_EMAIL": "previous-manager@example.test", "DEFAULT_FROM_EMAIL": "previous@example.test",
            **overrides,
        }
        code = """
import json
from vova import settings as config
print(json.dumps([config.EMAIL_HOST, config.EMAIL_PORT, config.EMAIL_USE_SSL, config.EMAIL_USE_TLS,
                  config.EMAIL_HOST_USER, config.MANAGER_EMAIL, config.DEFAULT_FROM_EMAIL,
                  config.EMAIL_BACKEND, config.EMAIL_TIMEOUT]))
"""
        return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False)

    def test_timeweb_switch_and_legacy_rollback(self):
        timeweb = self.config("timeweb", SECRET_MARKER)
        self.assertEqual(timeweb.returncode, 0, timeweb.stderr)
        self.assertNotIn(SECRET_MARKER, timeweb.stdout + timeweb.stderr)
        selected = json.loads(timeweb.stdout)
        self.assertEqual(selected[:6], ["smtp.timeweb.ru", 465, True, False, ADDRESS, ADDRESS])
        self.assertEqual(parseaddr(selected[6])[1], ADDRESS)
        self.assertEqual(selected[7], "django.core.mail.backends.smtp.EmailBackend")
        legacy = self.config("legacy", "")
        self.assertEqual(legacy.returncode, 0, legacy.stderr)
        self.assertEqual(json.loads(legacy.stdout)[:6], [
            "previous.example.test", 587, False, True, "previous@example.test", "previous-manager@example.test",
        ])
        missing = self.config("timeweb", "")
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("Set TIMEWEB_EMAIL_HOST_PASSWORD", missing.stderr)

    def test_timeweb_parameters_are_read_from_environment(self):
        changed = self.config("timeweb", SECRET_MARKER, TIMEWEB_EMAIL_TIMEOUT="20")
        self.assertEqual(changed.returncode, 0, changed.stderr)
        self.assertEqual(json.loads(changed.stdout)[8], 20)
        wrong_host = self.config("timeweb", SECRET_MARKER, TIMEWEB_EMAIL_PORT="8465", TIMEWEB_EMAIL_HOST="smtp.example.test")
        self.assertNotEqual(wrong_host.returncode, 0)
        self.assertIn("smtp.timeweb.ru on port 465", wrong_host.stderr)
        missing = self.config("timeweb", SECRET_MARKER, TIMEWEB_EMAIL_HOST="")
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("Set TIMEWEB_EMAIL_HOST", missing.stderr)
        insecure = self.config("timeweb", SECRET_MARKER, TIMEWEB_EMAIL_USE_SSL="False")
        self.assertNotEqual(insecure.returncode, 0)
        self.assertIn("Timeweb requires implicit TLS", insecure.stderr)

    def test_timeweb_rejects_noncorporate_addresses_and_no_implicit_legacy_switch(self):
        for key in ("HOST_USER", "DEFAULT_FROM_EMAIL", "MANAGER_EMAIL"):
            name = f"TIMEWEB_EMAIL_{key}"
            with self.subTest(key=name):
                wrong = self.config("timeweb", SECRET_MARKER, **{name: "personal@example.test"})
                self.assertNotEqual(wrong.returncode, 0)
                self.assertIn(name, wrong.stderr)
                self.assertNotIn("personal@example.test", wrong.stderr)
        missing_provider = self.config("", SECRET_MARKER)
        self.assertNotEqual(missing_provider.returncode, 0)
        self.assertIn("Set EMAIL_PROVIDER explicitly", missing_provider.stderr)

    @override_settings(EMAIL_PROVIDER="timeweb", MANAGER_EMAIL=ADDRESS,
                       DEFAULT_FROM_EMAIL=f'ООО "579" <{ADDRESS}>', EMAIL_HOST_PASSWORD=SECRET_MARKER)
    def test_deployment_check_reports_provider_and_revision_without_sending(self):
        output = StringIO()
        with patch.dict(os.environ, {"VERCEL_GIT_COMMIT_SHA": "17d93bedb85a574a3783c7c8d41f96eef530ebff"}):
            call_command("check_mail_routing", stdout=output)
        self.assertIn("Mail provider: timeweb", output.getvalue())
        self.assertIn("Corporate sender: yes", output.getvalue())
        self.assertIn("Corporate manager recipient: yes", output.getvalue())
        self.assertIn("Deployment commit: 17d93be", output.getvalue())
        self.assertNotIn(SECRET_MARKER, output.getvalue())
        self.assertEqual(len(mail.outbox), 0)

    def test_timeweb_password_must_come_from_process_environment(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            module = base / "vova" / "settings.py"
            module.parent.mkdir()
            source = Path(__file__).resolve().parents[1] / "vova" / "settings.py"
            module.write_bytes(source.read_bytes())
            (base / ".env").write_text(f"TIMEWEB_EMAIL_HOST_PASSWORD={SECRET_MARKER}\n", encoding="utf-8")
            env = {
                **os.environ, **TIMEWEB_ENV, "DJANGO_SKIP_DOTENV": "", "VERCEL": "", "DEBUG": "1", "DATABASE_URL": "",
                "EMAIL_PROVIDER": "timeweb",
            }
            env.pop("TIMEWEB_EMAIL_HOST_PASSWORD", None)
            result = subprocess.run([sys.executable, str(module)], env=env, capture_output=True, text=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Set TIMEWEB_EMAIL_HOST_PASSWORD", result.stderr)
        self.assertNotIn(SECRET_MARKER, result.stderr + result.stdout)

    def test_implicit_tls_validates_the_server_certificate(self):
        backend = EmailBackend(host="smtp.timeweb.ru", port=465, use_ssl=True, use_tls=False)
        self.assertIs(backend.connection_class, smtplib.SMTP_SSL)
        self.assertTrue(backend.ssl_context.check_hostname)
        self.assertEqual(backend.ssl_context.verify_mode, ssl.CERT_REQUIRED)

    @override_settings(EMAIL_PROVIDER="timeweb", TIMEWEB_EMAIL_ADDRESS=ADDRESS, EMAIL_HOST_PASSWORD=SECRET_MARKER)
    def test_credentials_are_not_in_html_or_http_files(self):
        self.assertNotEqual(SafeExceptionReporterFilter().get_safe_settings()["EMAIL_HOST_PASSWORD"], SECRET_MARKER)
        self.client.force_login(get_user_model().objects.create_superuser("mail-admin"))
        for path in ("/.env", "/.env.example", "/.git/config", "/vova/settings.py", "/static/.env", "/media/.env"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 404)
                self.assertNotContains(response, SECRET_MARKER, status_code=404)
        for route in ("management_settings", "admin:index", "home", "contacts"):
            response = self.client.get(reverse(route))
            self.assertNotContains(response, SECRET_MARKER)
            self.assertNotContains(response, "TIMEWEB_EMAIL_HOST_PASSWORD")
        contacts = self.client.get(reverse("contacts"))
        self.assertContains(contacts, f"mailto:{ADDRESS}")
        self.assertNotContains(contacts, "mailto:info@pakline.ru")

    @override_settings(EMAIL_PROVIDER="timeweb", TIMEWEB_EMAIL_ADDRESS=ADDRESS, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_smoke_command_and_redacted_failure(self):
        output = StringIO()
        call_command("verify_timeweb_mail", stdout=output)
        self.assertEqual(mail.outbox[-1].to, [ADDRESS])
        self.assertIn("SMTP принял письмо", output.getvalue())
        with patch("store.management.commands.verify_timeweb_mail.send_mail", side_effect=OSError(SECRET_MARKER)):
            with self.assertRaises(CommandError) as error:
                call_command("verify_timeweb_mail", stdout=output)
        self.assertNotIn(SECRET_MARKER, str(error.exception))


@override_settings(
    EMAIL_PROVIDER="timeweb",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", MANAGER_EMAIL=ADDRESS,
    DEFAULT_FROM_EMAIL=f'ООО "579" <{ADDRESS}>',
)
class MailWorkflowTests(TestCase):
    def post(self, name, payload, **kwargs):
        return self.client.post(reverse(name), payload, content_type="application/json", **kwargs)

    def test_registration_password_reset_and_email_change_reach_only_the_customer(self):
        customer = get_user_model().objects.create_user("buyer@example.test", "buyer@example.test")
        self.assertEqual(self.post("account_register", {"email": "new@example.test", "password": "signup-test"}).status_code, 200)
        self.assertEqual(self.post("account_password_reset", {"email": customer.email}).status_code, 200)
        self.client.force_login(customer)
        self.assertEqual(self.post("account_profile", {"email": "changed@example.test"}).status_code, 200)
        self.assertEqual([item.to for item in mail.outbox], [["new@example.test"], [customer.email], ["changed@example.test"]])
        self.assertTrue(all(parseaddr(item.from_email)[1] == ADDRESS for item in mail.outbox))

    def test_manager_gets_quote_and_each_order_method_after_commit(self):
        site = SiteSettings.get_solo()
        site.contact_email = site.contact_email_b2b = site.header_email = site.footer_email = "personal@example.test"
        site.save(update_fields=["contact_email", "contact_email_b2b", "header_email", "footer_email"])
        for index, (request_type, _label) in enumerate(CustomerRequest.TYPE_CHOICES):
            with self.subTest(request_type=request_type), self.captureOnCommitCallbacks(execute=True):
                response = self.post("create_customer_request", {
                    "name": "Клиент", "email": "buyer@example.test", "text": "Расчёт", "request_type": request_type,
                })
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(mail.outbox), index)
        customer = get_user_model().objects.create_user("buyer@example.test", "buyer@example.test")
        self.client.force_login(customer)
        category = Category.objects.create(name="Тестовая категория")
        product = Product.objects.create(
            category=category, name="Тестовый товар", price=100, status=Product.STATUS_PUBLISHED,
        )
        for method in ("invoice", "cash"):
            CartItem.objects.create(user=customer, product=product, quantity=1)
            with self.captureOnCommitCallbacks(execute=True):
                response = self.post("checkout_order", {
                    "full_name": "Клиент", "phone": "+79990000000", "email": customer.email,
                    "payment_method": method, "company": "ООО Тест", "company_inn": "7701234567",
                })
                self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual([item.to for item in mail.outbox], [[ADDRESS]] * (len(CustomerRequest.TYPE_CHOICES) + 2))
        self.assertTrue(all(parseaddr(item.from_email)[1] == ADDRESS and not item.cc and not item.bcc
                            for item in mail.outbox))
        self.assertIn("7701234567", mail.outbox[-2].body)
        self.assertIn("Оплата курьеру наличными", mail.outbox[-1].body)
        self.assertEqual(Order.objects.count(), 2)

    @override_settings(DEBUG=True)
    def test_smtp_failures_do_not_expose_details_or_create_undelivered_codes(self):
        with patch("store.services.accounts.send_mail", side_effect=smtplib.SMTPAuthenticationError(535, SECRET_MARKER)):
            with self.assertLogs("store.services.accounts", level="WARNING") as logged:
                response = self.post("account_register", {"email": "new@example.test", "password": "signup-test"})
        self.assertEqual(response.status_code, 503)
        self.assertNotContains(response, SECRET_MARKER, status_code=503)
        self.assertNotIn(SECRET_MARKER, " ".join(logged.output))
        self.assertFalse(EmailVerificationCode.objects.exists())

        with patch("store.notifications.send_mail", side_effect=smtplib.SMTPException(SECRET_MARKER)):
            with self.assertLogs("store.notifications", level="ERROR") as logged, self.captureOnCommitCallbacks(execute=True):
                response = self.post("create_customer_request", {"name": "Клиент", "email": "buyer@example.test", "text": "Расчёт"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(CustomerRequest.objects.exists())
        self.assertNotIn(SECRET_MARKER, " ".join(logged.output))

    def test_verification_limits_recipient_across_ips_and_expires(self):
        data = {"email": "limited@example.test", "password": "signup-test"}
        for n in range(4):
            self.assertEqual(self.post("account_register", data, REMOTE_ADDR=f"192.0.2.{n + 1}").status_code, 200)
        rejected = self.post("account_register", data, REMOTE_ADDR="192.0.2.10")
        self.assertEqual(rejected.status_code, 429)
        self.assertGreater(int(rejected.headers["Retry-After"]), 0)
        self.assertEqual(len(mail.outbox), 4)
        later = timezone.now() + timedelta(minutes=16)
        with patch("store.mail_throttle.timezone.now", return_value=later):
            self.assertEqual(self.post("account_register", data).status_code, 200)

    @override_settings(MAIL_TRUSTED_PROXY_IPS={"127.0.0.1"})
    def test_known_proxy_uses_its_client_ip_header(self):
        data = {"name": "Клиент", "email": "buyer@example.test", "text": "Расчёт"}
        for n in range(9):
            response = self.post("create_customer_request", data, REMOTE_ADDR="127.0.0.1",
                                 HTTP_X_REAL_IP=f"192.0.2.{n + 1}")
            self.assertEqual(response.status_code, 200)

    def test_quotes_rate_limit_ignores_forged_forwarded_for_outside_vercel(self):
        data = {"name": "Клиент", "email": "buyer@example.test", "text": "Расчёт"}
        with self.captureOnCommitCallbacks(execute=True):
            for n in range(9):
                response = self.post("create_customer_request", data, HTTP_X_FORWARDED_FOR=f"192.0.2.{n + 1}")
                self.assertEqual(response.status_code, 200 if n < 8 else 429)
        self.assertEqual(CustomerRequest.objects.count(), 8)
        self.assertEqual(len(mail.outbox), 8)
