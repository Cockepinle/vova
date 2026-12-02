from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.test import Client, TestCase
from django.urls import reverse

from .access import SECTION_PERMISSIONS
from .models import Category, CustomerRequest, Order, PageContent, Product


PASSWORD = "Frost!Copper-482"
User = get_user_model()


class ManagementSectionAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("primary-admin", password=PASSWORD)
        cls.customer = User.objects.create_user("buyer@example.test", "buyer@example.test", PASSWORD)
        cls.order = Order.objects.create(user=cls.customer, total=100)
        cls.quote = CustomerRequest.objects.create(name="Buyer", text="Quote", email=cls.customer.email)
        cls.category = Category.objects.create(name="Category", slug="category")
        cls.product = Product.objects.create(name="Hidden product", category=cls.category, price=10)
        cls.draft = PageContent.objects.create(page="custom-test", is_custom=True, slug="draft", is_visible=False)

    def login(self, client, username, password=PASSWORD):
        return client.post(reverse("management_login"), {"username": username, "password": password})

    def staff_payload(self, **overrides):
        return {
            "username": "quote-operator", "email": "operator@example.test", "is_active": "on",
            "password1": PASSWORD, "password2": PASSWORD,
            "sections": [SECTION_PERMISSIONS["orders"], SECTION_PERMISSIONS["requests"]],
            **overrides,
        }

    def create_operator(self):
        self.client.force_login(self.admin)
        self.assertRedirects(
            self.client.post(reverse("management_user_new"), self.staff_payload()),
            reverse("management_users"),
        )
        return User.objects.get(username="quote-operator")

    def test_staff_lifecycle_and_scoped_access(self):
        self.assertEqual(self.login(self.client, self.admin.username).status_code, 302)
        for route in ("management_products", "management_categories", "management_settings",
                      "management_orders", "management_requests", "management_users", "admin:index"):
            self.assertEqual(self.client.get(reverse(route)).status_code, 200, route)
        self.assertContains(self.client.get(reverse("management_user_new")), 'type="checkbox"')
        account = self.create_operator()
        self.assertTrue(account.is_staff)
        self.assertFalse(account.is_superuser)
        self.assertTrue(account.check_password(PASSWORD))
        self.assertNotEqual(account.password, PASSWORD)
        self.assertNotContains(self.client.get(reverse("management_users")), self.customer.username)

        operator = Client()
        self.assertEqual(self.login(operator, account.username).status_code, 302)
        dashboard = operator.get(reverse("management_dashboard"))
        for route in ("management_orders", "management_requests"):
            self.assertContains(dashboard, reverse(route))
            self.assertEqual(operator.get(reverse(route)).status_code, 200)
        for route in ("management_products", "management_categories", "management_settings", "management_users"):
            self.assertNotContains(dashboard, 'href="' + reverse(route) + '"')
            self.assertEqual(operator.get(reverse(route)).status_code, 403, route)
        self.assertNotContains(dashboard, "Пользовательские поля")
        for route, args in (
            ("management_product_new", []), ("management_product_edit", [self.product.pk]),
            ("management_product_delete", [self.product.pk]), ("management_media_upload_api", []),
            ("management_record_visibility", ["product", self.product.pk]),
            ("management_user_edit", [account.pk]), ("admin:auth_user_change", [self.admin.pk]),
        ):
            self.assertEqual(operator.post(reverse(route, args=args)).status_code, 403, route)

        self.assertEqual(operator.get(reverse("api_management_orders")).status_code, 200)
        self.assertEqual(operator.get(reverse("api_management_order_detail", args=[self.order.pk])).status_code, 200)
        self.assertEqual(operator.get(reverse("management_orders_export"), {"scope": "all"}).status_code, 200)
        self.assertEqual(operator.post(reverse("management_order_detail", args=[self.order.pk]),
                                       {"comment": "Reviewed"}).status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.comment, "Reviewed")
        self.assertEqual(operator.get(reverse("management_request_detail", args=[self.quote.pk])).status_code, 200)
        self.assertEqual(operator.post(reverse("management_request_bulk"), {
            "action": CustomerRequest.STATUS_PROCESSING, "ids": [self.quote.pk],
        }).status_code, 302)
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.status, CustomerRequest.STATUS_PROCESSING)
        with TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            self.quote.attachment.save("specification.pdf", ContentFile(b"quote attachment"))
            download = reverse("management_request_attachment", args=[self.quote.pk])
            self.assertEqual(operator.get(download).getvalue(), b"quote attachment")
            self.assertEqual(Client().get(download).status_code, 302)
        self.assertEqual(operator.get(reverse("product_detail", args=[self.product.slug]), {"preview": "1"}).status_code, 404)
        self.assertEqual(operator.get(reverse("custom_page", args=[self.draft.slug]), {"preview": "1"}).status_code, 404)

        edit = reverse("management_user_edit", args=[account.pk])
        orders_only = self.staff_payload(password1="", password2="", sections=[SECTION_PERMISSIONS["orders"]])
        self.assertRedirects(self.client.post(edit, orders_only), reverse("management_users"))
        self.assertEqual(operator.get(reverse("management_requests")).status_code, 403)
        self.assertEqual(operator.get(download).status_code, 403)
        self.assertEqual(operator.post(reverse("management_request_bulk"), {
            "action": "delete", "ids": [self.quote.pk],
        }).status_code, 403)
        self.assertTrue(CustomerRequest.objects.filter(pk=self.quote.pk).exists())
        self.assertEqual(operator.get(reverse("api_management_orders")).status_code, 200)
        self.assertEqual(operator.get("/media/requests/specification.pdf").status_code, 403)
        self.assertEqual(operator.get("/media/REQUESTS/specification.pdf").status_code, 403)
        self.assertRedirects(self.client.post(edit, {
            **orders_only, "is_active": "", "password1": "Change!Mirror-807", "password2": "Change!Mirror-807",
        }), reverse("management_users"))
        self.assertEqual(operator.get(reverse("management_orders")).status_code, 302)
        self.assertEqual(self.login(Client(), account.username, "Change!Mirror-807").status_code, 200)
        self.assertRedirects(self.client.post(edit, orders_only), reverse("management_users"))
        self.assertEqual(self.login(Client(), account.username, "Change!Mirror-807").status_code, 302)

    def test_quote_permission_does_not_grant_order_access(self):
        account = self.create_operator()
        account.user_permissions.remove(Permission.objects.get(codename="access_management_orders"))
        self.client.force_login(account)
        self.assertEqual(self.client.get(reverse("management_requests")).status_code, 200)
        for route in ("management_orders", "api_management_orders", "management_orders_export"):
            self.assertEqual(self.client.get(reverse(route)).status_code, 403)
        self.assertEqual(self.client.post(reverse("management_order_bulk")).status_code, 403)

    def test_delegated_manager_cannot_grant_more_access_or_take_over_accounts(self):
        manager = self.create_operator()
        manager.user_permissions.add(Permission.objects.get(codename="access_management_users"))
        privileged = User.objects.create_user("catalog-manager", is_staff=True)
        privileged.user_permissions.add(Permission.objects.get(codename="access_management_products"))
        self.client.force_login(manager)
        self.assertEqual(self.client.get(reverse("management_users")).status_code, 200)
        for account in (self.admin, manager, privileged):
            url = reverse("management_user_edit", args=[account.pk])
            self.assertEqual(self.client.post(url, self.staff_payload()).status_code, 403)
        for section in ("users", "products"):
            response = self.client.post(reverse("management_user_new"), self.staff_payload(
                username="forged", sections=[SECTION_PERMISSIONS[section]],
            ))
            self.assertTrue(response.context["form"].has_error("sections"))
        self.assertFalse(User.objects.filter(username="forged").exists())
        response = self.client.post(reverse("management_user_new"), self.staff_payload(
            username="weak", password1="123456", password2="123456",
        ))
        self.assertTrue(response.context["form"].has_error("password1"))

    def test_customer_login_preserved_and_storefront_cannot_authenticate_staff(self):
        account = self.create_operator()
        guest = Client()
        self.assertEqual(guest.post(reverse("account_login"), {
            "email": account.username, "password": PASSWORD,
        }, content_type="application/json").status_code, 400)
        self.assertEqual(guest.post(reverse("account_password_reset"), {
            "email": account.email,
        }, content_type="application/json").status_code, 404)
        self.assertEqual(guest.post(reverse("account_login"), {
            "email": self.customer.email, "password": PASSWORD,
        }, content_type="application/json").status_code, 200)
        self.assertEqual(guest.get(reverse("management_orders")).status_code, 302)
