import re

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase
from django.urls import reverse

from .models import CustomerProfile


class AccountProfileTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.user = users.objects.create_user("buyer@example.test", "buyer@example.test", "test-password")
        cls.other = users.objects.create_user("other@example.test", "other@example.test")
        CustomerProfile.objects.create(user=cls.user, company="Компания", phone="+79990000001", inn="123")

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse("account_profile")
        self.details = {"name": "Иван Иванов", "email": self.user.email, "company": "Новая компания", "phone": "+79990000002"}

    def post(self, **updates):
        return self.client.post(self.url, {**self.details, **updates}, content_type="application/json")

    def test_saves_own_profile_without_writing_other_accounts_or_privileges(self):
        response = self.post(user_id=self.other.pk, is_staff=True, is_superuser=True, inn="456", price_level="special")
        self.assertEqual(response.status_code, 200, response.content)
        self.user.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(self.user.get_full_name(), "Иван Иванов")
        self.assertEqual(self.user.customer_profile.company, "Новая компания")
        self.assertEqual(self.user.customer_profile.phone, self.details["phone"])
        self.assertEqual(self.user.customer_profile.inn, "123")
        self.assertEqual(self.user.customer_profile.price_level, CustomerProfile.PRICE_RETAIL)
        self.assertFalse(self.user.is_staff or self.user.is_superuser)
        self.assertEqual(self.other.get_full_name(), "")
        self.assertFalse(CustomerProfile.objects.filter(user=self.other).exists())
        self.assertContains(self.client.get(reverse("home")), self.details["phone"])

    def test_rejects_bad_fields_and_conflicting_email(self):
        for updates in ({"email": "invalid"}, {"email": self.other.email.upper()}, {"phone": "letters"},
                        {"company": "a" * 181}, {"name": "a" * 151}, {"phone": []}):
            with self.subTest(updates=updates):
                self.assertEqual(self.post(**updates).status_code, 400)
        self.user.refresh_from_db()
        self.assertEqual(self.user.get_full_name(), "")
        self.assertEqual(self.user.customer_profile.company, "Компания")

    def test_email_change_requires_code_and_updates_login(self):
        new_email = "new@example.test"
        self.assertTrue(self.post(email=new_email).json()["verification_required"])
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, self.details["email"])
        code = re.search(r"\b\d{6}\b", mail.outbox[-1].body).group()
        self.assertEqual(mail.outbox[-1].to, [new_email])
        self.client.force_login(self.other)
        self.assertEqual(self.post(email=new_email, code=code).status_code, 400)
        self.client.force_login(self.user)
        wrong_code = "111111" if code != "111111" else "222222"
        self.assertEqual(self.post(email=new_email, code=wrong_code).status_code, 400)
        saved = self.post(email=new_email, code=code)
        self.assertEqual(saved.status_code, 200, saved.content)
        self.user.refresh_from_db()
        self.assertEqual((self.user.username, self.user.email), (new_email, new_email))
        self.assertContains(self.client.get(reverse("home")), new_email)
        self.client.logout()
        login = reverse("account_login")
        for email, expected in ((self.details["email"], 400), (new_email, 200)):
            response = self.client.post(login, {"email": email, "password": "test-password"}, content_type="application/json")
            self.assertEqual(response.status_code, expected)

    def test_profile_requires_authentication_and_csrf(self):
        self.client.logout()
        self.assertEqual(self.post().status_code, 403)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, self.details, content_type="application/json").status_code, 403)
        client.get(reverse("home"))
        response = client.post(self.url, self.details, content_type="application/json", headers={
            "X-CSRFToken": client.cookies["csrftoken"].value,
        })
        self.assertEqual(response.status_code, 200)
